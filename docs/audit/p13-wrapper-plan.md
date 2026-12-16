# The wrapper route on Codex: the plan, ready to run, nothing spent

The question it must answer: when a command runs through `hookbrake wrap`, does the model receive the compacted output,
and does it still solve the task.

## Why this route exists, from Codex's own binary

Stage 2 established that a postToolUse hook on Codex cannot replace a tool result. That is half the picture. The pinned
binary's own strings show the other half:

- `PreToolUseHookSpecificOutputWire` has five elements including `updatedInput`, `permissionDecision` and
  `permissionDecisionReason`.
- Its own rejection message reads: `PreToolUse hook returned updatedInput without permissionDecision:allow` - so a
  PreToolUse hook **can rewrite the command before it runs**, provided it also decides allow.
- `PostToolUseHookSpecificOutputWire` has three elements, and the binary rejects `PostToolUse hook returned unsupported
  updatedMCPToolOutput` - no result replacement, consistent with what stage 2 measured.

So on this host the result cannot be rewritten after the fact, but the command can be rewritten before it. That is
enough to route every Bash call through `hookbrake wrap`, which compacts the output before the model ever reads it.
Correcting my earlier framing: the hook cannot replace a result, and it can rewrite a command.

## How the wrapper gets invoked inside `codex exec`

| path | mechanism | is it the wrapper, or the hook? |
| --- | --- | --- |
| **A, automatic** | HookBrake's PreToolUse hook returns `permissionDecision: allow` plus `updatedInput` whose command is `python -c '<launch code>' wrap --session <id> --cmd-file <file>`. `autowrap.rewrite_run_command` already builds exactly this string for Antigravity; it needs a Codex-shaped adapter that writes the Bash tool's command field instead of `CommandLine`. | the wrapper: the command that runs is `hookbrake wrap`, and the tool result the model reads is its output |
| **B, manual** | the agent is instructed to prefix each command with `hookbrake wrap --`. | the wrapper, but the measurement includes the agent's willingness to comply |
| **C, shell** | a function in his `~/.bashrc` wraps named commands for every shell. | the wrapper, and it changes his environment for everything |

A is the one to test. B exists only as a control for A: if A and B produce the same token numbers, the rewrite is
working and the agent's compliance is not doing the work.

## Arms, tasks, runs

Three arms: **native**, **A (hook rewrite)**, **B (manual prefix)**. Same five tasks, including the three negative
controls - `small-decisive-error` (134 characters, one decisive error), `short-output` (below any threshold),
`full-output-required` (fails if the full output is missing).

| stage | runs | what it proves |
| --- | --- | --- |
| W1 canary | 2 (native and A on `small-decisive-error`) | the rewrite fires, the wrapped command runs, and the model receives different bytes than native |
| W2 comparison | 5 tasks x 3 arms x 2 repeats = 30 | the paired comparison, with the controls holding |

W1 runs first and its two runs are invalid if the wrapped arm's tool output is byte-identical to native's.

## Cost, against his allowance

Measured per run in stage 2 with the same five tasks and a focused prompt: 23,282 to 42,688 tokens, mean about 31,000.
So W1 is about 60,000 tokens and W2 is about 0.75M-1.3M. At 13:32 IST his allowance read 24% of the five-hour window
and 50% of the weekly one; W2 at the mean is roughly a third of a five-hour window, and it can be run one task at a
time if he would rather see the burn as it goes.

## Which guards apply, from `canary_guards.py`

| guard | native | A (hook rewrite) | B (manual) |
| --- | --- | --- | --- |
| `hook_loaded` | not required | **required**: the rewrite comes from the hook, so a run without a visible hook invocation is native | **does not apply**: the hook never fires by design, and applying it would fail a valid run |
| `task_output` | required | required, against the **wrapped** command text - the hook's own invocation must never be mistaken for it | required, against the prefixed command |
| `arms_differ` | - | required: byte-identical output stops the set at that run | required |

The guard this route needs is now landed, not promised: **`wrapper_ran`** - the task command's executed form contains a
`hookbrake ... wrap` invocation, so a run on the native path is refused as native rather than quietly counted - and
**`output_shrank`** - the wrapped output must be smaller than native's, because a wrapper that runs and returns the
original bytes has not changed what the model reads. Without those, "the model received compacted output" is an
assumption, which is exactly what stage 2 was.

## What adoption costs him

- **Path A**: install HookBrake's hooks in the project (`.codex/hooks.json`, one command), and Codex must trust the
  project - either `--trust` on the invocation or the interactive trust prompt once. After that, every Bash call is
  rewritten without him or the agent typing anything. The cost is real and should be said plainly: the hook returns
  `permissionDecision: allow`, so HookBrake becomes the thing that permits those commands. A bug there blocks work or
  allows something it should not, which is a security surface, not a convenience.
- **Path B**: nothing to install, and every command must be prefixed. That is the agent's reliability as much as the
  product's, and it is why B is a control rather than the plan.
- **Path C**: a shell function in his profile, which changes every shell he opens, not just the agent's. Not proposed.

An agent can write the hooks file itself. It cannot make an existing Codex session trust the project on his behalf: that
acknowledgement is his, once per project.
