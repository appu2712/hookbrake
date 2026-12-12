# Support matrix: what has actually been tested per tool

The front page says what HookBrake hooks for each tool. This page says how far each adapter has been tested, in
the same words the front page used to carry, so nothing is claimed beyond what was run.

| Tool | Live-tested |
| --- | --- |
| Claude Code | No |
| Gemini CLI | No |
| Cursor | Only `wrap` and MCP, in one toy CLI test; native hooks not confirmed |
| Codex CLI | Only `wrap` and MCP, in one toy Codex session (wrap, MCP and retry-block checks passed; the MCP non-execution was constrained by the prompt, so it is advisory, not enforcement proof). The project-level hook file is covered by tests, not a live session |
| Antigravity CLI | No |

"Live-tested: No" means the adapters follow each tool's documented hook format but have not been run in live
sessions by the maintainers. The Cursor row records the one live toy test that was run; it is not evidence for
other versions or for the IDE.

## Per-tool detail

**Claude Code.** Native hooks: `hookbrake install --claude`. Not run in a live session by the maintainers.

**Gemini CLI.** Native hooks: `hookbrake install --gemini`. Google ended "Login with Google" for consumer Gemini
CLI accounts on 2026-06-18 and points those users to Antigravity CLI; Standard and Enterprise follow a separate
schedule. Not run in a live session by the maintainers.

**Cursor.** Native hooks: `hookbrake install --cursor`, following Cursor's documented hook format. In one toy test
with cursor-agent CLI 2026.11.22 the installed hooks showed no activity and a 3rd identical failing command was not
blocked, so native hooks are not confirmed for that CLI version. `hookbrake wrap` and the advisory MCP server
(`hookbrake mcp`) worked in the same toy test. Not tested in the Cursor IDE.

**Codex CLI.** Project-level hooks: `hookbrake install --codex` writes `.codex/hooks.json` in the project you run
it in (Codex loads that file for trusted projects only), with a pre-tool check on `Bash`. `HOOKBRAKE_CODEX_MODE=full`
before installing adds a check on `apply_patch` edits too (`=guard` writes only that one). `hookbrake wrap` still
guards a single command, and `hookbrake audit --agent codex` reads past sessions. Only `wrap` and MCP have been
exercised, in one toy Codex session: wrap, MCP and retry-block checks passed, and the MCP non-execution there was
constrained by the prompt, so it is advisory, not enforcement proof. The project-level hook file is covered by
tests, not a live session.

**Antigravity CLI.** Project-level hooks: `hookbrake install --antigravity` writes `.agents/hooks.json`, runs the
firewall on `run_command`, `write_file` and `edit_file`, and rewrites `run_command` through `hookbrake wrap`. The
advisory MCP server (`hookbrake mcp`, stdio) can also be added through Antigravity's documented MCP config. Tested
with payload fixtures and a real bash run; the Windows PowerShell path of `wrap --cmd-file` is untested, and no live
Antigravity session has been run.
