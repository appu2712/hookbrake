"""Minimal ADVISORY MCP server over stdio (`hookbrake mcp`).

It exposes three read-only, side-effect-free tools:
  hookbrake_check_command  - would the PreToolUse firewall allow this shell command?
  hookbrake_redact_text    - scrub recognised secrets from a piece of text.
  hookbrake_retrieve       - read back the full original of a compacted tool output from its handle.
It is NOT enforcement: the model decides whether to call it, and it never sees other tools' calls. Use the hooks or
`hookbrake wrap` to enforce. Nothing is logged: stderr carries only fixed diagnostics, never request content.

Protocol (https://modelcontextprotocol.io/specification/2026-07-28/, stdio transport = newline-delimited JSON-RPC):
  - modern revision 2026-07-28: stateless; each request carries _meta with io.modelcontextprotocol/protocolVersion;
    server/discover supported; results carry resultType "complete"; unsupported version -> error -32022.
  - legacy revision 2025-11-25: `initialize` handshake, then tools/list and tools/call.
Not implemented: resources, prompts, subscriptions, pagination, authorization (stdio uses environment), progress.
Limits: one message per line, max MAX_LINE bytes; text/command inputs capped at MAX_TEXT characters.
"""
from __future__ import annotations

import json
import sys
from typing import Any, Dict, IO, List, Optional

from . import __version__
from .adapters import HarnessType, HookEvent
from .config import ConfigError, HookBrakeConfig, load_config
from .firewall import check_pre_tool_firewall
from .redactor import redact_secrets
from .retrieval import HandleError, read as read_handle, search_dirs as retrieval_dirs
from .config import strict_redaction_enabled as _strict_redaction

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
SUPPORTED = [MODERN, LEGACY]
META_VERSION = "io.modelcontextprotocol/protocolVersion"
META_SERVER_INFO = "io.modelcontextprotocol/serverInfo"
MAX_LINE = 2_000_000
MAX_TEXT = 200_000
SERVER_INFO = {"name": "hookbrake", "version": __version__}
INSTRUCTIONS = (
    "Advisory checks only. These tools do not intercept or block anything; the host must use HookBrake hooks or "
    "`hookbrake wrap` for enforcement."
)

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "hookbrake_check_command",
        "title": "Check a shell command against HookBrake's firewall",
        "description": "Advisory: reports whether HookBrake's PreToolUse firewall would block a shell command, and why. "
                       "Does not run the command and does not enforce anything.",
        "inputSchema": {
            "type": "object",
            "properties": {"command": {"type": "string", "maxLength": MAX_TEXT, "description": "Shell command text"}},
            "required": ["command"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "hookbrake_redact_text",
        "title": "Redact recognised secrets from text",
        "description": "Advisory: replaces recognised secret patterns (cloud keys, tokens, DB URL passwords, private keys) "
                       "with placeholders. Generic NAME=value secrets are not recognised.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string", "maxLength": MAX_TEXT, "description": "Text to scrub"}},
            "required": ["text"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "hookbrake_retrieve",
        "title": "Read the full original of a compacted tool output",
        "description": "Returns the stored, byte-exact original of an output HookBrake compacted, by the handle "
                       "printed on that output ('retrieve full output: hookbrake retrieve hb-...'). Reads the local "
                       "store only; it cannot fetch anything else. Use offset and limit to page a large original.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "handle": {"type": "string", "maxLength": 80, "description": "Handle from a compacted output, e.g. hb-1a2b3c4d5e6f"},
                "offset": {"type": "integer", "minimum": 0, "description": "Start character (default 0)"},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_TEXT, "description": "Maximum characters to return"},
            },
            "required": ["handle"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "hookbrake_ask",
        "title": "Find definitions, callers, or a conditional implementation path",
        "description": "Query the workspace index: 'where is X defined', 'callers of X', or 'what breaks if X changes' "
                       "for bounded lexical and import hints. For a closed-world flat Python dispatch path use "
                       "'reach module.Class.method from module.entry with mode'. It traces one fixed mode and gives "
                       "evidence or UNKNOWN. Use shell for unsupported paths. Source is not executed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "maxLength": 400, "description": "The question, e.g. 'callers of parse_config'"},
                "root": {"type": "string", "maxLength": 4096, "description": "Repository root (default: the server's working directory)"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
]

# JSON-RPC / MCP error codes
PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS, INTERNAL_ERROR = -32700, -32600, -32601, -32602, -32603
UNSUPPORTED_VERSION = -32022


# Static tool list: safe to cache for a minute (server/utilities/caching: ttlMs >= 0, cacheScope public|private).
CACHE_TTL_MS = 60000


class _RpcError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code, self.message, self.data = code, message, data


def _err(rid: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    e: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        e["data"] = data
    return {"jsonrpc": "2.0", "id": rid, "error": e}


def _record_response_accounting(payload: Dict[str, Any], duplicate: bool, summary: str) -> None:
    """Fifth directive, section 4: an MCP response is model-visible, so its cost is recorded rather than assumed.

    The baseline is the duplicated form (the payload serialized twice), because that is what a host reading only the
    text field would receive. With duplication on the recorded saving is therefore zero; with it off the saving is
    the dropped copy minus the short summary line that replaces it. These are characters on the wire and a
    conservative token bound, not provider billing: the provider sees the host's own request, which this server does
    not observe, so provider usage stays None.
    """
    try:
        from .config import load_config
        from .state import StateStore
        from . import tokens as _tokens

        cfg = load_config()
        serialized = json.dumps(payload, ensure_ascii=False)
        baseline = serialized * 2
        emitted = serialized * (2 if duplicate else 1) + ("" if duplicate else summary)
        StateStore(cfg.home_dir / "state.db").record_metric(
            session_id="mcp",
            event_type="mcp_accounting",
            chars_saved=len(baseline) - len(emitted),
            reason=f"duplicate_payload={str(duplicate).lower()}",
            gross_chars=len(baseline),
            overhead_chars=len(emitted) - len(serialized),
            est_tokens_saved=max(0, _tokens.savings_lower(baseline, emitted)),
            provider_usage_tokens=None,
        )
    except Exception:  # noqa: BLE001 - accounting must never change the wire result
        pass


def _text_result(payload: Dict[str, Any], is_error: bool, modern: bool) -> Dict[str, Any]:
    """One representation of the payload, or two when duplication is switched on (audit finding C19).

    Both revisions this server speaks define `structuredContent`, so the serialized copy in `content[0].text` is a
    compatibility duplicate rather than a requirement: it doubles the payload on every MCP call, which is the opposite
    of what the product is for. The default keeps the duplicate because whether a host reads the structured field
    cannot be established without a live host; `mcp_duplicate_payload = false` sends one representation, and the tests
    pin both shapes so the switch is a decision rather than a leap.
    """
    payload = _redacted_payload(payload)
    res: Dict[str, Any] = {"structuredContent": payload, "isError": is_error}
    if _duplicate_payload():
        res["content"] = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
    else:
        # `content` is required by the result schema; with duplication off it carries the short human-readable line
        # the host may display, not a second copy of the payload.
        summary = payload.get("summary") if isinstance(payload, dict) else None
        res["content"] = [{"type": "text", "text": summary if isinstance(summary, str) and summary
                           else ("error" if is_error else "ok")}]
    if modern:
        res["resultType"] = "complete"
    _record_response_accounting(payload, _duplicate_payload(), res["content"][0]["text"])
    return res


def _redacted_payload(value: Any, depth: int = 0) -> Any:
    """The payload with every string redacted, at the one place every tool result passes through.

    The MCP tools return text the model reads: an artifact's stored copy, an answer built from repository
    files, a command's output. Redaction at the surface that emits it is what makes the map in
    docs/audit/secret-data-path.md true for this server, rather than a promise that each tool remembered.
    A dict, list, tuple or string is walked; anything else is returned unchanged.
    """
    if depth > 12:
        return value
    if isinstance(value, str):
        if not value or len(value) > 2_000_000:
            return value
        try:
            from .config import load_config
            from .redactor import redact_secrets

            return redact_secrets(value, strict=_strict_redaction(load_config())).text
        except Exception:  # noqa: BLE001 - a redaction failure must not change the wire shape
            return value
    if isinstance(value, dict):
        return {k: _redacted_payload(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redacted_payload(v, depth + 1) for v in value]
    return value


def _duplicate_payload() -> bool:
    """Whether a tool result carries the payload twice. Default true: see _text_result."""
    try:
        from .config import load_config

        return bool(getattr(load_config(), "mcp_duplicate_payload", True))
    except Exception:  # noqa: BLE001 - a config failure must not change the wire shape
        return True


def _tool_check_command(args: Dict[str, Any]) -> Dict[str, Any]:
    cmd = args.get("command")
    if not isinstance(cmd, str) or len(cmd) > MAX_TEXT:
        raise _RpcError(INVALID_PARAMS, "command must be a string of at most %d characters" % MAX_TEXT)
    try:
        cfg = load_config()
    except ConfigError as exc:
        return {"error": "config_error", "message": str(exc)[:300]}
    ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="mcp", tool_name="Bash", tool_input={"command": cmd})
    res = check_pre_tool_firewall(ev, cfg)
    return {"allowed": bool(res.allowed), "action": res.action, "rule_id": res.rule_id, "reason": res.reason,
            "advisory": True}


def _tool_redact_text(args: Dict[str, Any]) -> Dict[str, Any]:
    text = args.get("text")
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise _RpcError(INVALID_PARAMS, "text must be a string of at most %d characters" % MAX_TEXT)
    try:
        cfg = load_config()
    except ConfigError as exc:
        return {"error": "config_error", "message": str(exc)[:300]}
    r = redact_secrets(text, strict=_strict_redaction(cfg))
    return {"redacted_text": r.text, "count": r.count, "types": list(r.types_found), "advisory": True}


def _tool_retrieve(args: Dict[str, Any]) -> Dict[str, Any]:
    """Stored original text for a retrieve handle, paged. Unknown handle -> error payload, never an exception."""
    handle = args.get("handle")
    if not isinstance(handle, str) or len(handle) > 80:
        raise _RpcError(INVALID_PARAMS, "handle must be a string of at most 80 characters")
    offset = args.get("offset", 0)
    limit = args.get("limit", MAX_TEXT)
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise _RpcError(INVALID_PARAMS, "offset must be a non-negative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > MAX_TEXT:
        raise _RpcError(INVALID_PARAMS, "limit must be an integer between 1 and %d" % MAX_TEXT)
    try:
        cfg = load_config()
    except ConfigError as exc:
        return {"error": "config_error", "message": str(exc)[:300]}
    try:
        text = read_handle(handle, retrieval_dirs(cfg.artifacts_dir))
    except HandleError as exc:
        return {"error": "bad_handle", "message": str(exc)[:200]}
    if text is None:
        return {"error": "not_found", "handle": handle,
                "message": "no stored output for this handle; it was never issued here or the store was cleared"}
    chunk = text[offset:offset + limit]
    return {
        "handle": handle,
        "chars_total": len(text),
        "offset": offset,
        "returned_chars": len(chunk),
        "truncated": offset + len(chunk) < len(text),
        "text": chunk,
    }



def _tool_ask(args: Dict[str, Any]) -> Dict[str, Any]:
    from pathlib import Path

    from .agenttools import answer as _answer

    query = str(args.get("query") or "")
    if not query:
        return {"error": "query_required"}
    root = Path(str(args.get("root") or ".")).resolve()
    if not root.is_dir():
        return {"error": "root_not_a_directory"}
    if query.strip().startswith("reach ") and not root.is_relative_to(Path.cwd().resolve()):
        return {"error": "semantic_root_outside_workspace"}
    try:
        result = _answer(query, root)
    except Exception as exc:  # noqa: BLE001 - a tool call reports, it does not crash the server
        return {"error": "ask_failed", "detail": exc.__class__.__name__}
    return {"text": result.render(), "found": result.found, "intent": result.intent, "subject": result.subject,
            "files_consulted": result.looked_at, "freshness": result.freshness}

_HANDLERS = {"hookbrake_check_command": _tool_check_command, "hookbrake_redact_text": _tool_redact_text,
             "hookbrake_retrieve": _tool_retrieve, "hookbrake_ask": _tool_ask}


def handle_message(msg: Any, state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Return a response dict, or None for notifications. `state` only records that a legacy initialize happened."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
        return _err(None, INVALID_REQUEST, "Invalid Request")
    method = msg.get("method")
    if not isinstance(method, str):
        return None  # a response or malformed message from the client: ignore
    if "id" not in msg:
        return None  # notification: never answered
    rid = msg["id"]
    if isinstance(rid, bool) or not isinstance(rid, (str, int)):
        return _err(None, INVALID_REQUEST, "id must be a string or integer")
    params = msg.get("params", {})
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _err(rid, INVALID_PARAMS, "params must be an object")
    try:
        return {"jsonrpc": "2.0", "id": rid, "result": _dispatch(method, params, state)}
    except _RpcError as exc:
        return _err(rid, exc.code, exc.message, exc.data)
    except Exception:  # noqa: BLE001  never leak request content or tracebacks
        return _err(rid, INTERNAL_ERROR, "Internal error")


def _dispatch(method: str, params: Dict[str, Any], state: Dict[str, Any]) -> Dict[str, Any]:
    meta = params.get("_meta")
    modern = isinstance(meta, dict) and META_VERSION in meta
    if method == "initialize":  # legacy handshake
        requested = params.get("protocolVersion")
        state["legacy"] = True
        return {"protocolVersion": LEGACY, "capabilities": {"tools": {}}, "serverInfo": dict(SERVER_INFO),
                "instructions": INSTRUCTIONS} if isinstance(requested, str) else _bad("protocolVersion required")
    if method == "ping":
        return {}
    if modern:
        version = meta[META_VERSION]
        if version not in (MODERN,):
            raise _RpcError(UNSUPPORTED_VERSION, "Unsupported protocol version",
                            {"supported": SUPPORTED, "requested": version if isinstance(version, str) else str(version)})
    elif method == "server/discover":
        # discover without _meta: answer anyway so a probing client learns the supported versions
        modern = True
    elif not state.get("legacy"):
        raise _RpcError(INVALID_REQUEST, "Missing _meta protocol version; supported versions: " + ", ".join(SUPPORTED))
    if method == "server/discover":
        return {"resultType": "complete", "supportedVersions": SUPPORTED, "capabilities": {"tools": {}},
                "ttlMs": CACHE_TTL_MS, "cacheScope": "public",
                "_meta": {META_SERVER_INFO: dict(SERVER_INFO)}, "instructions": INSTRUCTIONS}
    if method == "tools/list":
        res: Dict[str, Any] = {"tools": TOOLS}
        if modern:
            res["resultType"] = "complete"
            res["ttlMs"] = CACHE_TTL_MS      # required on modern list results (spec 2026-07-28 server/utilities/caching)
            res["cacheScope"] = "public"     # static list, identical for all callers
        return res
    if method == "tools/call":
        name = params.get("name")
        handler = _HANDLERS.get(name) if isinstance(name, str) else None
        if handler is None:
            raise _RpcError(INVALID_PARAMS, "Unknown tool")
        args = params.get("arguments", {})
        if not isinstance(args, dict):
            raise _RpcError(INVALID_PARAMS, "arguments must be an object")
        payload = handler(args)
        return _text_result(payload, is_error="error" in payload, modern=modern)
    raise _RpcError(METHOD_NOT_FOUND, "Method not found")


def _bad(message: str) -> Dict[str, Any]:
    raise _RpcError(INVALID_PARAMS, message)


def serve(stdin: IO[str] = None, stdout: IO[str] = None) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    state: Dict[str, Any] = {}
    while True:
        line = stdin.readline(MAX_LINE + 1)
        if not line:
            return 0
        if len(line) > MAX_LINE:
            # drain the rest of the oversized line, then reject
            while line and not line.endswith("\n"):
                line = stdin.readline(MAX_LINE)
            resp: Optional[Dict[str, Any]] = _err(None, INVALID_REQUEST, "Message too large")
        elif not line.strip():
            continue
        else:
            try:
                msg = json.loads(line)
            except ValueError:
                resp = _err(None, PARSE_ERROR, "Parse error")
            else:
                resp = _err(None, INVALID_REQUEST, "Batch requests are not supported") if isinstance(msg, list) else handle_message(msg, state)
        if resp is not None:
            stdout.write(json.dumps(resp, ensure_ascii=False, separators=(",", ":")) + "\n")
            stdout.flush()


def main() -> int:
    from .cli import harden_stdio

    harden_stdio()
    return serve()
