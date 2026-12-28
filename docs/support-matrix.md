# Support matrix: what has actually been tested per tool

The front page says what HookBrake hooks for each tool. This page says how far each adapter has been tested, in
the same words the front page used to carry, so nothing is claimed beyond what was run.

| Tool | Live-tested |
| --- | --- |
| Claude Code | No |
| Gemini CLI | No |
| Cursor | Only `wrap` and MCP, in one toy CLI test; native hooks not confirmed |
| Codex CLI | Only `wrap` and MCP, in one toy Codex session (wrap, MCP and retry-block checks passed; the MCP non-execution was constrained by the prompt, so it is advisory, not enforcement proof). The project-level hook file is covered by tests, not a live session |
| Antigravity CLI | `wrap` and the advisory MCP server, in live 1.6.0 sessions; native hooks not confirmed live. MCP: registration accepted, tools not surfaced in print mode (see STAGE1-PROBE.md) |
| Grok Build | No. Adapter prepared from Cursor's shell-hook format, off by default, payload shape unverified |
| Generic / other hosts | Not a host and not supported: no installer flag, and an unreadable payload warns once per session and runs unguarded |

"Live-tested: No" means the adapters follow each tool's documented hook format but have not been run in live
sessions by the maintainers. The Cursor row records the one live toy test that was run; it is not evidence for
other versions or for the IDE.

## Deny proof, per host

Live-testing an adapter and proving that the host blocks a command are different questions. The second one is answered
by `hookbrake selfcheck`, and the results, the method and what is still unproven are in
[host-verification.md](host-verification.md). On 24 December 2026, on build 0.5.10: the installed hook answered a
known-bad command with that host's documented deny encoding for Claude Code, Codex CLI, Cursor, Antigravity CLI and
Gemini CLI, and **no host had been shown blocking in a live session**, because no host CLI was installed on the machine
the check was built on. `hookbrake selfcheck --live --host <name>` is the command that closes each row.

## Per-tool detail

**Claude Code.** Native hooks: `hookbrake install --claude`. Not run in a live session by the maintainers.

**Gemini CLI.** Native hooks: `hookbrake install --gemini`. Google ended "Login with Google" for consumer Gemini
CLI accounts on 2026-06-18 and points those users to Antigravity CLI; Standard and Enterprise follow a separate
schedule. Not run in a live session by the maintainers.

**Cursor.** Native hooks: `hookbrake install --cursor`, following Cursor's documented hook format. In one toy test
with cursor-agent CLI 2026.11.22 the installed hooks showed no activity and a 3rd identical failing command was not
blocked, so native hooks are not confirmed for that CLI version. `hookbrake wrap` and the advisory MCP server
(`hookbrake mcp`) worked in the same toy test. Not tested in the Cursor IDE.

**Codex CLI.** Project-level hooks: `hookbrake install --codex` writes `.codex/hooks.json` at the repository root,
with a pre-tool check on `Bash`. `HOOKBRAKE_CODEX_MODE=full` before installing adds a check on `apply_patch` edits too
(`=guard` writes only that one). `hookbrake wrap` still guards a single command, and `hookbrake audit --agent codex`
reads past sessions. Only `wrap` and MCP have been exercised, in one toy Codex session: wrap, MCP and retry-block
checks passed, and the MCP non-execution there was constrained by the prompt, so it is advisory, not enforcement
proof. The project-level hook file is covered by tests, not a live session.

Codex runs a project's hooks only when **both** of these hold, and it fails silently when either does not:

- **The project is trusted.** Codex loads `.codex` hooks only from trusted project layers, recorded as
  `[projects."<path>"] trust_level = "trusted"` in `$CODEX_HOME/config.toml`. `codex exec --trust` sets it once.
- **The hook itself is reviewed.** Codex records trust against the hook definition's own hash and skips an
  unreviewed hook, so a reinstall, which rewrites the command, is a new hook to review. Open `/hooks` in the CLI to
  review it, or pass `--dangerously-bypass-hook-trust` for one run.

Neither is sufficient alone: `--trust` records the project and the hook still does not run, and
`--dangerously-bypass-hook-trust` does nothing while the project is untrusted. `hookbrake install --codex` reads
`$CODEX_HOME/config.toml` and prints which of the two is missing, because "installed" is not "loaded" and an install
that reported only the first was reporting a guard the host never read.

**Antigravity CLI.** Project-level hooks: `hookbrake install --antigravity` writes `.agents/hooks.json`, runs the
firewall on `run_command`, `write_file` and `edit_file`, and rewrites `run_command` through `hookbrake wrap`. The
advisory MCP server (`hookbrake mcp`, stdio) can be added through Antigravity's documented MCP config. Tested
with payload fixtures and a real bash run; the Windows PowerShell path of `wrap --cmd-file` is untested.

Live sessions on 1.6.0 now exist: fourteen comparison sessions plus canaries exercising `wrap`, and one authorised
probe session for MCP. What the probe established: `agy mcp add` registers the server and the host lists it as
enabled, but the session's tool inventory is unchanged, with no hookbrake tool and no namespaced variant, and the host
log shows no attempt to start the server. That is non-discovery under the tested configuration (global
`mcp_config.json`, print mode, pinned model), not a statement that Antigravity cannot load MCP servers at all: the
host's lazy `call_mcp_tool` dispatch path is untested. Details in [STAGE1-PROBE.md](STAGE1-PROBE.md).
