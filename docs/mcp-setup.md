# Installing HookBrake as an MCP server

`hookbrake mcp` is a stdio MCP server that gives an agent two advisory tools:

- `hookbrake_check_command`: would HookBrake's firewall block this shell command, and why.
- `hookbrake_redact_text`: scrub recognised secrets from text.

Both are read-only. The server never runs the command and never edits a file.

**It is advisory, not enforcement.** The model decides whether to call a tool, and an MCP server cannot see or stop the other tools a client runs. Attaching this server does not block anything on its own. For enforcement use the hooks (`hookbrake install`) or the wrapper (`hookbrake wrap`). It also does not compact output: compaction lives in the wrap path, so an agent with only this server attached gets no token saving.

## The command

```bash
pip install hookbrake        # or: pipx install hookbrake
hookbrake mcp                # speaks newline-delimited JSON-RPC on stdin/stdout
```

The server is a single stdio process; every client below starts it the same way. `hookbrake mcp` needs no arguments, no port and no token. Its `serverInfo` reports the installed version, which is how you confirm which build a client is running.

Check it before wiring any client:

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"probe","version":"1"}}}' '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' | hookbrake mcp
```

Two JSON-RPC replies, the second listing the two tools. If you see nothing, the binary is not on `PATH` for the process the client starts: use the absolute path to `hookbrake` (for pipx, `~/.local/bin/hookbrake`) in the config below.

## Claude Desktop

Config file, by platform (Claude Desktop's own documentation):

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- Linux: `~/.config/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "hookbrake": {
      "command": "hookbrake",
      "args": ["mcp"]
    }
  }
}
```

Restart Claude Desktop after saving. The tools appear under the tools menu of a chat.

## Claude Code

```bash
claude mcp add --transport stdio hookbrake -- hookbrake mcp
```

That writes the entry for you. For a project-scoped entry you can also add it by hand to `.mcp.json` in the project root, or to `~/.claude.json` for your user scope, in the same `{"mcpServers": {...}}` shape as above. `claude mcp list` shows what is configured.

## Codex CLI

```bash
codex mcp add hookbrake -- hookbrake mcp
codex mcp list
```

Codex stores it in `~/.codex/config.toml` (or `.codex/config.toml` in a trusted project) as a `[mcp_servers.hookbrake]` table with `command` and `args`. Adding it by hand looks like:

```toml
[mcp_servers.hookbrake]
command = "hookbrake"
args = ["mcp"]
```

## Gemini CLI

Gemini CLI reads `mcpServers` from `~/.gemini/settings.json`, or from `.gemini/settings.json` in a project:

```json
{
  "mcpServers": {
    "hookbrake": {
      "command": "hookbrake",
      "args": ["mcp"]
    }
  }
}
```

## VS Code (Copilot agent mode)

Run **MCP: Add Server** from the Command Palette, choose **Command (stdio)**, and enter `hookbrake mcp`. VS Code's guided flow writes the entry for you at the scope you pick (workspace or user profile); choose workspace scope if you want to share it through source control. This is the flow VS Code's documentation gives; the entry it writes is the same command and args as the JSON above.

## Cursor

Cursor configures MCP servers with a `{"mcpServers": {...}}` entry in the same shape as Claude Desktop. I could not verify Cursor's current config file path from its documentation while writing this page (the docs page did not resolve to readable content), so this page does not state a path: use Cursor's own MCP settings screen and enter command `hookbrake`, args `mcp`. If you know the path for your Cursor version, the JSON block above is what goes in it.

## Verifying it is connected

1. `hookbrake mcp` from a shell, with the probe above: two replies, the second listing `hookbrake_check_command` and `hookbrake_redact_text`.
2. In the client, the server shows as connected and both tools are listed with their descriptions.
3. Ask the model to call `hookbrake_check_command` with `rm -rf /`. It returns `"allowed": false`, `"rule_id": "destructive-rm"` and `"advisory": true`.
4. Ask it to call `hookbrake_redact_text` with a test token. It returns the text with `<REDACTED:...>` in place of the secret.

If the client starts the server but the tools never appear, the usual cause is the client not finding `hookbrake` on `PATH`; replace `hookbrake` with the absolute path.

## What it will not do

- **Not enforcement.** It cannot block another tool's call, and a model that ignores the tools is not stopped by them.
- **No compaction and no loop breaking.** Those run in `hookbrake wrap` or the hook adapters.
- **No resources, prompts, subscriptions, pagination or authorization.** Tools only. Requests are capped at 200,000 characters and one message per line at 2,000,000 bytes.
- **No logging of request content.** Nothing from a request is written to the state database.
- **Python 3.10 and a hand-written `config.toml`:** if the global config uses TOML the fallback parser cannot read (inline tables, dates, multi-line strings, nested arrays), HookBrake blocks tool calls with a `[hookbrake:config-error]` message until the file is fixed. Use simple `key = value` lines, or Python 3.11+.

Protocol details, the tested handshake and the review behind it: [MCP.md](MCP.md).
