# HookBrake MCP server (advisory)

`hookbrake mcp` runs a stdio MCP server (newline-delimited JSON-RPC). It exposes three read-only tools:

- `hookbrake_check_command`: would HookBrake's firewall block this shell command, and why.
- `hookbrake_redact_text`: scrub recognised secrets from text.
- `hookbrake_retrieve`: read back the full original of a compacted tool output from its `hb-` handle, with `offset` and `limit` to page a large one. It reads the local store only.

**The MCP server does not compact output and does not block retry loops.** Output compaction and the identical-retry block run through `hookbrake wrap` (the path exercised in the pilot runs) or a hook adapter, where the host tool's hook interface allows replacing tool output (not confirmed in live sessions), so an agent with only this server attached gets neither. Use `wrap` when measuring token use.

**This is not enforcement.** The model chooses whether to call a tool, and an MCP server cannot see or stop other tools' calls. Keep using `hookbrake install` (hooks) or `hookbrake wrap` for enforcement.

Protocol: serves MCP revision 2026-07-28 (per-request `_meta`, `server/discover`) and the 2025-11-25 `initialize` handshake. Not implemented: resources, prompts, subscriptions, pagination, authorization. Inputs are capped at 200,000 characters and one message per line at 2,000,000 bytes. Nothing from a request is logged.

Modern results for `server/discover` and `tools/list` carry `ttlMs` (60000) and `cacheScope` ("public"), which the 2026-07-28 caching page requires (https://modelcontextprotocol.io/specification/2026-07-28/server/utilities/caching).

Tested with a scripted peer and a real stdio subprocess. An independent review (not part of this repo's tests) exercised the legacy 2025-11-25 handshake with the Python MCP SDK 2.3.0 and MCP Inspector 2.17.0 over stdio (list, call, errors). The modern 2026-07-28 path has only raw-protocol probes, no real client. No hosting app (Claude, Cursor, etc.) was tried.

Per-platform setup (Claude Desktop, Claude Code, Codex, Gemini CLI, VS Code, Cursor), the exact command and how to verify a connection: [mcp-setup.md](mcp-setup.md).

Example client config (verify the exact file and keys in your client's docs):

    { "command": "hookbrake", "args": ["mcp"] }

## Python 3.10 config note
Python 3.10 has no `tomllib`, so HookBrake uses a small fallback parser. If your global `~/.hookbrake/config.toml` uses TOML the fallback cannot read (inline tables, dates, multi-line strings, nested arrays), HookBrake falls back to its built-in default rules and says so on stderr (`[hookbrake:config-fallback]`, naming the file and the key), so your customisations are not in effect until you fix the file. Edit that file to use simple `key = value` lines and string arrays, or use Python 3.11+. `hookbrake redact` and `hookbrake install --uninstall` still work while the file is broken.

## Upgrading
Run `hookbrake install` again after upgrading: the Gemini hook timeout is now written as 5000 (milliseconds); older installs wrote 5.
