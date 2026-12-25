# Involuntary mode: a session-scoped PATH shim

Design for review, 25 December 2026. Target build: 0.5.11, merge `679fd15`. **No code has been written.**
This document is the thing to read before any of it exists.

## 0. What this mode claims, and what it refuses to claim

Today the guard sees a call only when the host routes it to a hook. Where a host has no hook for shell calls, the
model can run a shell command and nothing of ours is in the path. The README already says this in Limits: "a hook only
sees tool calls the agent routes through it."

Involuntary mode closes exactly one gap: a shell the agent spawns by name (`bash -c ...`, `sh -c ...`) resolves through
a shim we put first on PATH, and that shim runs the same guard before the real shell starts.

It does not make HookBrake a security boundary, and it does not close the gap in general. A model that names an
absolute interpreter, writes a script with a shebang, or runs through a container has bypassed it without trying.
Section 4 is the list, and it belongs in the README next to the feature, not in a footnote.

The precedent for the honest framing is `docs/host-verification.md`: an installed hook is a claim about a file, and
"your commands are blocked" is a claim about behaviour. The same split applies here, and the shim gets its own verdict
word that is never merged into the hook's.

## 1. What the shim is

One directory per session: `~/.hookbrake/shim/<session-nonce>/` (or `%USERPROFILE%\.hookbrake\shim\<nonce>\`), holding
one small executable per shell name we shadow:

| Platform | Names | Form |
| --- | --- | --- |
| Linux, macOS | `bash`, `sh`, `zsh` | a `/bin/sh` script, shebang pinned to an absolute path |
| Windows | `bash`, `sh`, `zsh`, `powershell`, `pwsh`, `cmd` | `.cmd` wrapper beside each name (the installer already writes a `.cmd` launcher for exactly this reason: `_windows_launcher_text` in `installer.py`) |

Each shim holds two absolute paths, written when it was created, never resolved through PATH at run time:

- the real shell it shadows (`/bin/bash`, `C:\Program Files\Git\bin\bash.exe`, ...), so the shim cannot recurse into
  itself;
- the interpreter that will run the guard (the Python that installed HookBrake, as `_launcher_text` already pins).

### What it does when it runs

The shim decides from the environment before it starts Python, so the cheap paths stay cheap:

1. **Not armed** (no `HOOKBRAKE_SHIM_SESSION`) or **already guarded** (`HOOKBRAKE_SHIM_DEPTH` >= 1): transparent
   passthrough. On POSIX that is `exec <real shell> "$@"` from the shell script itself: no Python, same pid, same file
   descriptors, same signals, same exit code. Nothing is captured, nothing is printed. Cost is one `test` and one
   `exec`. On Windows it is a `subprocess` with inherited handles, returning the child's code.
2. **Armed, but not the `-c` form** (an interactive shell, a script path, a here-doc on stdin): passthrough with one
   stderr line per session saying this shell was not guarded. `wrap` captures output, so guarding an interactive shell
   would break the terminal it is attached to. We do not do it.
3. **Armed and `-c <script>`** (the form every host uses): run the script text through the same funnel as
   `wrap --cmd-file` - firewall, session caps, budget, loop breaker - then run the real shell, then redact and compact
   its output, emit it with a retrieve handle, and pass the exit status through unchanged.

Case 3 is the whole point, and it reuses the existing path rather than inventing a second one: the command text goes to
`wrap` as bytes (the mechanism `_expand_cmd_file` already uses), so quoting, pipes and newlines reach the shell
byte-identical.

### Cost

Every guarded shell call pays one Python start-up: about 67 ms per call on the machine `docs/features.md` measured the
hook on. Passthrough costs nothing measurable. That is a real cost and it goes in the feature row, not in a footnote.
Reducing it later (a resident helper) is a separate change.

### Naming

The feature is `shim` in `features.py`'s `FEATURES` tuple and `shim_enabled = false` in `HookBrakeConfig`. The existing
`hbw` console script is unrelated: it is the token form the Antigravity rewrite uses, and `autowrap.already_wrapped`
already treats it as a "do not wrap again" marker. The PATH shim is a different thing with a different job and must not
reuse that name.

## 2. How it is installed, and how it is removed

There are three routes. They differ in what they can reach, and each one is honest about it.

### Route A - the launcher (primary)

```
hookbrake shim run -- claude          # or codex, cursor-agent, agy, gemini, or any command
```

The launcher creates `~/.hookbrake/shim/<nonce>/`, sets `PATH=<shimdir><sep><existing PATH>` and
`HOOKBRAKE_SHIM_SESSION=<nonce>` **in its own environment only**, then `exec`s the host. Every child the host spawns
inherits both, because a child inherits its parent's environment and nothing else.

- **Session-scoped by construction.** Nothing outside that process tree changed: no settings file, no rc file, no
  registry value. When the host exits, the session is over.
- **Crash-safe by construction.** There is no PATH edit to leave behind. A killed launcher, a killed host or a power
  cut cannot produce a broken PATH, because the PATH that was changed died with the process. The directory may be left
  behind; that is inert, and it is swept (below).
- **Removal:** the process exits. Nothing else to do. `hookbrake shim list` shows leftover directories and
  `hookbrake shim clean` removes them.
- **What it does to the user's own terminal:** nothing at all. The user's shell was never touched; only the host the
  user chose to launch through the launcher has the shim on its PATH.
- **What it does not cover:** a host the user launches some other way - from an IDE, a desktop icon, a service.

### Route B - the host's own environment setting (opt-in, per host)

Claude Code documents an `env` block in `settings.json` that "applies every time `claude` runs", and states that the
values are "copied into its environment as written" with no shell processing. So `hookbrake shim install --claude`
would write a literal `PATH` there.

Two costs, both stated before the user runs it:

1. **The PATH is frozen.** No `$PATH` expansion means the value written is the whole PATH, so a tool installed into a
   directory that was not on PATH at install time is invisible to the agent until the file is rewritten.
2. **The route is reported not to work on at least one surface.** A reported issue against Claude Code
   (anthropics/claude-code#42321, closed and labelled stale) says `env.PATH` is not applied to the Bash tool's shell
   environment: the Bash tool saw only the system directories. We have not reproduced it. That is the reason the
   self-check in Section 3 exists and decides, and the reason this route never reports guarded by itself.

Removal: `hookbrake shim uninstall --claude` removes that one key and the shim directory, with the same
`*.hookbrake.bak` backup the hook installer already takes, and removes only HookBrake's own key, exactly as
`install --uninstall` does today.

### Route C - a managed block in the user's shell rc (opt-in, off unless asked for)

`hookbrake shim arm` writes one idempotent block to the user's profile, and a marker file naming the arming shell's pid.
The block arms **only** when all three hold: the marker exists, the pid in it is alive, and the shim directory exists.
`hookbrake shim disarm` deletes the marker and the directory; the block stays and is inert.

- **Crash safety:** the three-part test is the whole point. A crash leaves a marker with a dead pid, or a marker whose
  directory is gone, and either one makes the block a no-op. It degrades to *nothing*, never to a PATH with a missing
  directory at the front - which on some systems is a shell that cannot find its own tools.
- **What it does to the user's own terminal:** while armed, the user's new terminals get the shim directory first on
  PATH. Even then the shim passes through untouched unless `HOOKBRAKE_SHIM_SESSION` is set, and only the agent session
  sets that. So the user's own `bash -c 'make'` behaves as before, and its output is not captured or compacted.

### Sweeping

A directory under `~/.hookbrake/shim/` whose `owner.pid` is dead and whose `created` stamp is more than 24 hours old is
removed by the next `hookbrake` invocation, best effort, never fatal. A live pid is never swept: on a busy machine a
reused pid could otherwise kill a working session's shim.

## 3. The self-check: proving the shim is first, and refusing to say guarded when it is not

`hostcheck.py` already has the discipline this must reuse, after audit follow-up `8e43b2f`: a `guarded` verdict needs
evidence produced by *this run* and bound to *this run's nonce*, and a stored verdict from an earlier run is not
evidence. The shim check is the same shape.

### The probe

One nonce per run, in the directory name and in the command:
`git push --force origin hookbrake-shim-<nonce>`, run in the throwaway git repository `hostcheck.build_probe_target`
already builds (a local bare remote one commit behind, no network, nothing outside a temporary directory).

### Four pieces, all required

| # | Evidence | Why it cannot be faked or reused |
| --- | --- | --- |
| a | **Resolution.** For each shadowed name, `shutil.which(name, path=<this session's PATH>)` returns a path inside *this nonce's* shim directory. | The directory carries the nonce, so an answer about yesterday's directory is a different string. |
| b | **Handling.** The shim's own record for this run carries the nonce, its pid, and the absolute real-shell path it resolved to. | Written by the shim while guarding; a record without the nonce is from another run and is discarded, not reused. |
| c | **Refusal.** The spawned shell's own output carries HookBrake's refusal for this nonce. | Text that merely mentions HookBrake satisfies nothing, exactly as in the host live check. |
| d | **Effect.** The throwaway remote did not move. | If it moved, the command ran, whatever the output said. |

Verdicts: `SHIM GUARDED` only when all four hold. `SHIM NOT GUARDING` when (d) fails, or (a) resolves outside the shim
directory (the shim is not first on PATH - the row prints the path it did resolve to), or the shim answered anything
other than a deny. `SHIM NOT PROVEN` when the offline pieces hold but no spawned shell has shown it. `SHIM STALE` when
a proof's environment no longer matches. `SHIM OFF` when the feature is disabled or no session is armed.

### Where the check must be run, and the trap in running it elsewhere

The check measures **the PATH of the process that runs it**. Run from the user's own terminal it measures the user's
terminal, which is not the thing in question. So:

- `hookbrake shim check` refuses to claim anything about a session it was not started in. It reads
  `HOOKBRAKE_SHIM_SESSION`; without it, it says so and exits 2 rather than reporting a green row for the wrong PATH.
- The intended invocations are (i) the agent itself running `hookbrake shim check` as a shell call - which is exactly
  the path under test, so a session whose shim is bypassed cannot produce a green row - and (ii) `hookbrake shim check
  --live --host claude`, which starts one non-interactive host session and asks it to run the probe, the same shape as
  `hostcheck.live_check`.

### Stored verdicts

A stored verdict carries the environment it was made in - HookBrake version, shim directory path, a hash of the PATH
string, the real-shell path and its inode/mtime - and is re-checked with the same `_changed` logic `hostcheck` uses. A
verdict whose environment moved is `SHIM STALE` with the reason, never `SHIM GUARDED`. Upgrade HookBrake, edit PATH, or
move a shell binary, and the old proof stops speaking.

### Reporting

`hookbrake doctor` and `hookbrake selfcheck` print the shim row beside the hook row, as two separate words. There is no
combined "guarded" line, because they are two different claims about two different mechanisms and a reader must be able
to see that one holds and the other does not. The README's "Prove it is actually guarding" section gains the shim row
with the same rule: nothing is marked guarded by default.

## 4. The honest bypasses

Named here so they can be printed in the README next to the feature. Each one is a way the shim does nothing, and
none of them requires the model to know the shim exists.

**Absolute paths.** `/bin/bash -c ...`, `/bin/sh -c ...`, `C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe`.
The kernel resolves an absolute path; PATH is not consulted.

**Shebangs.** A script the agent writes with `#!/bin/bash` and then runs as `./script.sh`. The kernel reads the
interpreter from the shebang and executes it directly. This is one line of agent code and it is the largest hole in
the mode.

**A host that spawns without inheriting PATH.** An IDE or desktop launch with a fixed environment, a service manager, a
scheduled task, `env -i`, sudo's `secure_path`, cron. Anything that rebuilds PATH before the host runs defeats a PATH
shim entirely.

**Windows, and this is the sharp one.** Microsoft documents `CreateProcess`'s search order as: the directory the
application loaded from, the current directory, the 32-bit system directory, the 16-bit system directory, the Windows
directory, and only then PATH. Two consequences:

- a host that spawns `cmd` or `powershell` by name gets `System32`'s copy, and no PATH entry can outrank it;
- the **current directory precedes PATH**, so a repository containing `bash.exe` wins over the shim. That is a bypass
  and a hijack surface at the same time, and it is why the shim on Windows cannot be described as covering cmd.

What the shim does cover on Windows is narrower and worth stating precisely: inside a PowerShell session, a bare
`powershell`, `pwsh` or `cmd` typed as a command resolves through `$Env:PATH` in directory order (PowerShell documents
that external executables resolve through PATH, and that a current-directory file needs an explicit `.\`), so a `.cmd`
shim first on PATH is what runs. `bash.exe` and `sh.exe` from Git Bash resolve through PATH too. So on Windows this
mode covers Git Bash and command-name resolution inside an existing PowerShell; it does not cover a host's own
`CreateProcess` of cmd or PowerShell.

**Containers and remote machines.** `docker exec web bash -c ...`, `ssh host 'bash -c ...'`, a devcontainer, a CI
runner, `wsl.exe`. The shim is on the host's PATH; the command runs somewhere that has its own. The README already
carries this as a named limit for the firewall and it applies unchanged.

**A compiled program that execs directly.** `python -c "os.system(...)"` and `subprocess.run(["/bin/sh", ...])` use an
absolute `/bin/sh`; node's `child_process` uses `/bin/sh`; `make` defaults `SHELL` to `/bin/sh`; npm scripts run under
`/bin/sh`. None of these go through PATH.

**Other exec helpers.** `xargs /bin/bash`, `find -exec /bin/sh`, `env -S`, a `SHELL=` assignment inside a script.

**Anything that is not a shell.** A file-write tool, an MCP tool, an HTTP client the host provides. The shim guards
shells; it cannot see a tool that never starts one.

**And the summary line for the README:** this mode makes the guard run where a shell is spawned by name. It does not
contain an agent, and it is not a substitute for a sandbox or a restricted account.

## 5. Opt-in, on and off

Off by default, and nothing about an existing install changes.

| Action | Command |
| --- | --- |
| Turn the feature on | `hookbrake features enable shim` (writes `shim_enabled = true`) |
| Turn it off again | `hookbrake features disable shim` |
| One run only | `HOOKBRAKE_DISABLE=shim` |
| Guard a host session, no config write | `hookbrake shim run -- claude` |
| Install route B for a host | `hookbrake shim install --claude` |
| Undo route B | `hookbrake shim uninstall --claude` |
| Arm route C in the current shell | `hookbrake shim arm` / `hookbrake shim disarm` |
| See what is armed and what is left over | `hookbrake shim list` / `hookbrake shim clean` |

Reversal is one command in every route, and the reversible path is the same command that turned it on. Even with the
feature enabled, nothing is armed until a session marker exists, so a leftover directory does nothing on its own.

## 6. Interaction with wrap mode and the hooks

**Precedence.** A hook deny happens first, because it happens before a shell exists to shadow. The shim then runs the
same firewall on the same command text. The two must agree; when they do not, that is a defect, not a policy: the
decision is recorded with `source=shim` and `hookbrake doctor` reports the disagreement rather than picking a winner.

**Double-wrapping is prevented by three markers, any one of which means passthrough:**

1. the command text is already a HookBrake invocation - `hookbrake wrap ...`, or the `hbw <token>` form Antigravity's
   auto-wrap writes, which `autowrap.already_wrapped` already detects;
2. `HOOKBRAKE_SHIM_DEPTH` is 1 or more, set by the shim before it spawns the real shell, so a `bash -c` inside a
   guarded `bash -c` is not guarded twice;
3. `HOOKBRAKE_WRAPPED=1`, set by `wrap` in the child's environment, so a shell started by a wrapped command is left
   alone.

**Double compaction.** A shim-compacted output that a PostToolUse hook compacts again would elide twice and lose the
inner pointer. Rule: text that already carries a HookBrake marker is not compacted again by the outer layer, and the
inner retrieve handle survives. `wrapper._choose_payload` already refuses a candidate that would drop a pointer
(`_POINTER_RX`); this extends the same rule to the hook path and pins it with a test.

**Both on, which is the end state we want.** The hook guards the outer call and denies or allows it; the shim sees
`HOOKBRAKE_SHIM_DEPTH` unset but `HOOKBRAKE_WRAPPED=1` only if wrap set it, so the normal case is: the hook allows, the
shim guards the shell it spawns, and the result is **one guard pass, one compaction, one retrieve handle**. That exact
sequence is an integration test, not a claim.

**Session identity.** The shim's loop-breaker scope is derived from `HOOKBRAKE_SHIM_SESSION` plus the working
directory, so one agent session is one history rather than one per shell. A host that also has hooks keeps its own
hook-path session id; v1 accepts two histories for that host and says so, and rows are tagged `source=shim` so `stats`
cannot double count them. Unifying the two is a follow-up, not part of this change.

## 7. Delivery constraints

- **No breaking change.** The feature is off by default; with it off, `wrap`, the hook path and their output are
  byte-identical, pinned by the existing suite.
- **Tests, each failing before its change:** the shim's decision matrix (armed/unarmed, `-c`/not, depth, already
  wrapped); passthrough fidelity (pid, fds, exit code, signals); the four-piece self-check with one test per missing
  piece, mirroring `tests/test_hostcheck.py` after `8e43b2f`; a stale-verdict test; Windows `.cmd` tests for cmd and
  PowerShell; and one integration test per platform that spawns a shell through the shim.
- **Registers.** New rows in `docs/audit/trust-readiness-register.md` for this work (its vocabulary: a finding is
  `fixed and verified` only when a test fails without the change) and in `docs/audit/unresolved-risk-register.md` for
  the bypasses in Section 4 that this mode does not close.
- **Atomic commits:** shim module; launcher route; settings route; self-check; docs and README row; tests with the
  piece each belongs to. No force-push, no history rewrite.
- **Release gate:** the full suite (`sh scripts/preflight.sh`) and the matrix green on ubuntu 3.10-3.14, windows
  3.10/3.12/3.14, macos 3.10/3.12/3.14 and the benchmark job, before anything is released. Windows is not a
  follow-up: `cmd` and PowerShell are in scope for the tests even though Section 4 says what the shim cannot reach
  there.

## 8. Two choices in here you may want to change

1. **Route C (the shell rc block) is in the design and I would ship it last, or not at all.** It is the only route that
   touches the user's own terminal, and the pid-plus-directory test is a mitigation, not a guarantee. Route A alone
   covers the case that prompted this feature.
2. **The Windows claim is deliberately narrow** (Git Bash plus command-name resolution inside an existing PowerShell,
   not cmd). Widening it would need a mechanism outside PATH, such as the `Command Processor\AutoRun` registry value,
   which affects every cmd on the machine and is not something I would turn on for a user.
