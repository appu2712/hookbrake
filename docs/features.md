# Every feature

Six guards are on the front page because they stop something that has already happened. Everything else is here.
All of it ships, all of it is switchable, and nothing on this page is a claim the front page makes.

Off by default unless stated. Turn one on with `hookbrake features enable <name>`; each is skipped if it errors, and
`HOOKBRAKE_DISABLE=<name>` turns one off for a single run. Four of the seventeen are commands rather than switches
(`mcp-cost`, `mcp-vet`, `reasoning` and `project-report`); `hookbrake features list` marks them, and
`features enable` on one says so instead of pretending to switch it.

On by default: the command firewall (including the extended database, cloud and Windows rules), secret redaction, the
loop breaker, the edit guard, config-write protection, output compaction and package-name detection.

## Where state lives, and why

Two locations, split by who has to write to them.

- **Session files, in the workspace.** `<repo>/.hookbrake/` holds the token files a rewritten command reads and the
  wrapper's record of a run it could not guard. A host sandbox commonly makes everything outside the working tree
  read-only, so this is the only place the sandboxed process can write. The directory carries its own `.gitignore`
  holding `*`, so `git status` stays clean and `git add -A` cannot stage it, and it is 0700.
- **Decision state, outside the workspace.** Loop-breaker counters, session caps, the project budget, provenance
  approvals and retry control live in the global state directory, written by the hook, which runs in the host process
  and is not sandboxed.

The split is the point. A guard whose loop-breaker counters or budget records the guarded process could edit is not a
guard, and the model's own shell runs inside the workspace. So the model can read and write `<repo>/.hookbrake/`, and
all it finds there is command text it wrote itself and a record that a run was not guarded. It cannot reach the
decisions.

If the workspace cannot be written either (a read-only checkout), the token falls back to the global directory and the
reader searches both. If no store can be opened at all, the command still runs and HookBrake says so in one line,
naming the protections that are not enforced in that session: loop breaker, session caps, project budget, provenance
gate approvals and retry control. `hookbrake doctor` shows the same afterwards, under `state store`.

## Budgets and spend

- `budget` - warn at 80% and at 100% of a project's token budget.
- `caps` - stop a session past a step, time or repeat limit.
- `ratelimit` - warn when the API starts rate-limiting, or a call repeats fast.
- `cost_pressure` - add one instruction per session asking the model to spend fewer tool calls and not re-read what it already has. Measured on Codex: median 0.906 across five families, two wins and three washes, correctness equal. Off by default; the figures and their limits are in `docs/measured-results.md`. Codex and Claude Code only: on a
  machine whose installed hosts cannot carry it, the list marks it unavailable and `features enable` refuses,
  because a switch that reads as on and does nothing is worse than one that is off.

## Safety

- `injection` - warn when tool output looks like instructions aimed at the model. It matches English phrasings plus
  one rule covering German, French, Spanish and Italian, and nothing else. A warning, not a filter.
- `secret-scan` - warn on secrets with no known prefix.
- `package` - **on by default**; detect an install or `npx` naming a package that does not exist on PyPI or npm.
  Catches names that were never registered; does not catch a registered typosquat. The only feature that makes a
  network request: one `HEAD` carrying the package name and nothing else, only on install commands, cached, inside a
  500 ms budget for the whole command, and skipped when a private index is configured. `hookbrake features disable
  package` turns it off.
- `log` - tamper-evident record of what was blocked.
- `firewall-ext` - **on by default**; extra rules for Windows, cloud and databases.
- `protected-paths` - folders the agent may never delete or overwrite.
- `shim` - **involuntary mode, off by default**: a session-scoped PATH shim so a shell the agent spawns by name
  (`bash -c`, `sh -c`, `zsh -c`, and on Windows `powershell`, `pwsh`, `cmd`) runs through the same firewall,
  loop breaker, redactor and compactor `wrap` uses. Arm it with `hookbrake shim run -- <host>`; prove it with
  `hookbrake shim check` inside that session. Covers a shell spawned by name only - an absolute path, a shebang,
  a container or another machine, a host that rebuilds PATH, and a program that execs its own interpreter all
  bypass it. The list is in the README and in docs/audit/involuntary-mode-design.md.
- `mcp-vet` - scan an MCP server's tool text for injection-style content (the same phrasings the injection notice
  matches, and nothing else).

## Cost and measurement

- `mcp-cost` - what an MCP server's tool list costs in tokens.
- `reasoning` - hidden reasoning tokens per session.
- `report --by project` - token use per project.
- `latency` - how long each hook call takes.

## Output

- `style` - ask once per session for shorter replies.
- `shapes` - shrink big JSON, diffs and tables, saying what was elided.

## Two of these are honest-but-weak, and it is why they are here

`injection` is a text heuristic: a plainly worded attack passes it, and the limits section on the front page says so.
Output compaction measures at parity on small outputs, which is why the size floor passes anything under 10,000
characters through untouched. Both are useful behind a switch. Neither belongs in a headline.
