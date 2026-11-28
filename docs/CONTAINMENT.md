# What HookBrake covers, and what needs a sandbox

HookBrake runs inside the hook or command wrapper of a coding tool. It sees only the actions that tool sends to it. It checks command text and tool output with pattern rules. That makes it a useful second layer, not a security boundary.

## What it cannot stop
- Actions that never reach a hook: a tool or MCP server that is not hooked, a subagent whose calls skip hooks (see https://github.com/anthropics/claude-code/issues/34692, reported, not tested here), anything you run yourself.
- A script the agent writes and then runs, which deletes files or sends data itself.
- Commands built so the pattern does not see them (encoded strings, indirection).
- Secrets with no recognised format, unless `strict_policy` is on, and then only `NAME=value` forms.

## Strict policy (opt in)
Set `strict_policy = true` in your own global `hookbrake.toml`. A repo-level file can turn it on but never off. It adds:
- denies for `git reset --hard`, `git clean -f/-d`, `git checkout -- .`, `git restore .`;
- denies for `terraform/tofu/pulumi destroy`, `kubectl delete namespace`, SQL `DROP DATABASE/SCHEMA/TABLE`;
- denies for a bare environment dump (`printenv`, `env`, `export -p`);
- redaction of generic `NAME=value` secrets (names containing PASSWORD, SECRET, TOKEN, API_KEY, PRIVATE_KEY, ACCESS_KEY, values of 12 or more characters) in output and a deny when such text is in a `git commit` or `git tag` command.
These are off by default because they stop routine work for many people and can redact values that are not secrets.

## Stronger containment (separate from HookBrake)
Use the tool's own enforcement or an isolated environment, then keep HookBrake as an extra layer:
- Claude Code: sandboxed Bash with filesystem and network-domain limits, and permission deny rules. https://code.claude.com/docs/en/sandboxing , https://code.claude.com/docs/en/permissions
- Gemini CLI: sandbox via flag, environment variable or settings. https://geminicli.com/docs/cli/sandbox/
- Codex CLI: `sandbox_mode` and approval policy. https://github.com/openai/codex/blob/main/codex-rs/prompts/templates/permissions/sandbox_mode/workspace_write.md
- Any tool: a container or VM with no real credentials, scoped tokens and limited network.
These settings change over time; check the linked pages. HookBrake did not verify them against live tools.

## `hookbrake doctor`
Read-only. It reports whether a hookbrake entry appears in the Claude, Gemini and Cursor settings files, whether `strict_policy` is on, and `unknown` for every sandbox or container check, because HookBrake cannot verify those. A setting in a file does not prove enforcement.
