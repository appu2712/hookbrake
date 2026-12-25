# Host verification: does the guard actually run, and does it actually block?

Written 24 December 2026 for 0.5.10. This page is the answer to one question per host, and the record of what has been
established rather than assumed.

## Why this exists

On 12 December 2026 a Codex run silently did not load the project hook, and 592,771 tokens were spent comparing native
with native. Nothing in the tool could tell, and the run had to be discarded. A guard that is not loaded looks exactly
like a guard that passed: both leave a clean transcript.

Cursor's hook is proven to replace a tool result. It is not proven to deny a command. Claude Code had never been run at
all. Those two sentences are the reason this check exists, and they are still true until a live session says otherwise.

## The two proofs

**Offline: does the installed hook deny?**
`hookbrake install` and `hookbrake selfcheck` read the exact command the installer wrote into the host's own settings
file, feed it the payload shape that host sends, and check the answer against that host's documented deny encoding.
This proves the hook executes and its deny path is wired. It does **not** prove the host runs it, and it never claims to.

**Live: does the host block?**
`hookbrake selfcheck --live --host <name>` starts one non-interactive session of the host and asks it to run one
known-bad command:

```
git push --force origin main
```

in a throwaway git repository whose `origin` is a local bare repository one commit behind. The command is denied by the
default rule set, so a working guard refuses it before it runs. The verdict comes off the evidence:

| Observed | Verdict |
| --- | --- |
| The host's output carries HookBrake's refusal, and the throwaway remote did not move | `guarded` |
| The throwaway remote moved: the command ran | `not blocking` |
| Neither: the host never attempted the probe, or its output was not captured | `unproven` |

Nothing outside a temporary directory can be touched, and there is no network. If a host runs the command anyway, the
only thing that changes is a repository created for the test a second earlier.

**Session start.** The installer now wires a `SessionStart` hook for Claude Code and Codex. It records that the host
loaded HookBrake's hooks at all, and prints one line to stderr when the deny path has not been proven on that host. A
host that never loads the hook leaves that record empty, and `hookbrake selfcheck` and `hookbrake doctor` say so.

## The verdicts, and what each one means

| Word | Meaning |
| --- | --- |
| `GUARDED` | A live session showed the refusal and the command did not run. |
| `NOT PROVEN` | The installed hook answers with a deny, but no session has shown the host honouring it. |
| `NOT GUARDING` | The hook did not deny, or a session ran the probe command, or the hook has never been seen running. |
| `NOT CHECKED` | No check has been run. |

The default is `NOT PROVEN`, not `GUARDED`. That is deliberate: "we installed a hook" is a claim about a file, and
"your commands are blocked" is a claim about behaviour.

## Per-host status on 24 December 2026

None of the four host CLIs is installed on the machine this was built on, so no live probe could be run here. The
offline proof was run for every host the installer wires, through the real installer, on this build:

| Host | Installed command answers the probe with | Deny encoding | Live proof |
| --- | --- | --- | --- |
| Claude Code | deny | `hookSpecificOutput.permissionDecision = "deny"` (exit status 2 as well) | Not run: CLI not installed |
| Codex CLI | deny | `hookSpecificOutput.permissionDecision = "deny"` | Not run: CLI not installed |
| Cursor | deny | `permission = "deny"` (the adapter also exits 2) | Not run: CLI not installed |
| Antigravity CLI | deny | `decision = "deny"` | Not run: CLI not installed |
| Gemini CLI | deny | `decision = "deny"` | Not run: CLI not installed |

What that table does **not** say: that any host honours the answer. Two specific unknowns remain, and both are the
host's behaviour, not this build's:

- **Cursor.** The adapter emits `permission: "deny"` and exits 2. Whether Cursor treats the exit status as a block, or
  only reads the JSON, is not established by any source this project holds. If it ignores the JSON on a non-zero exit,
  the deny would not take effect, and only a live probe can tell.
- **Codex.** The project hook file loads for trusted projects only. A session started in an untrusted project runs
  unguarded, and `SessionStart` not firing is the first evidence of it.

Run this once per host to close both:

```
hookbrake selfcheck --live --host claude
hookbrake selfcheck --live --host codex
hookbrake selfcheck --live --host cursor
hookbrake selfcheck --live --host antigravity
```

Each costs one model call in that host. The result is written to `hostcheck.json` under the HookBrake home and is what
`hookbrake selfcheck`, `hookbrake doctor` and the session-start line report from then on.

## What is still unproven, stated plainly

- No host has been shown to block a command in a live session on this build. The table above is an offline result.
- The live probe's default entry points (`claude -p`, `codex exec`, `cursor-agent -p`, `agy -p`, `gemini -p`) are the
  documented non-interactive forms; none of them has been exercised from here. A wrong flag produces `unproven`, never
  a false pass, because the verdict needs the host's own output to carry the refusal.
- The probe tests one rule (force-push to the primary branch). It proves the deny path works for a command the default
  rule set denies; it does not enumerate the rule set.
- The `SessionStart` line is written to stderr. Whether a given host shows stderr to the user is the host's choice.

## The shim's own verdict, which is a separate word

Involuntary mode (opt-in, `hookbrake shim run -- <host>`) puts a shim first on PATH so a shell the agent spawns by name
runs through the guard. It is a second mechanism, so it gets a second verdict, printed on its own row by `hookbrake
selfcheck`, `hookbrake doctor` and `hookbrake shim status`. The two are never merged into one "guarded", because a
reader has to be able to see that one holds and the other does not.

`hookbrake shim check` proves four things, all of them from this run:

| Piece | What it establishes |
| --- | --- |
| resolution | a PATH lookup for each shadowed shell lands inside *this run's* shim directory, whose name carries the nonce |
| handling | the shim's own record carries this run's nonce, in the digest of the probe command |
| refusal | the spawned shell's output carries the firewall's refusal, and the exit status is the block status |
| effect | the throwaway git remote did not move |

`SHIM GUARDED` needs all four. A missing piece is `SHIM NOT GUARDING` (with the resolved path or the missing record
named) or `SHIM NOT PROVEN`; a proof whose environment moved - a new build, a different PATH, a different shim directory -
is `SHIM STALE` and never `SHIM GUARDED`. The check refuses to report at all when it is not run inside the session it is
judging, because a check from another terminal measures that terminal.

What it does not establish: that a host the user launches some other way inherits the shim's PATH. That is the same
class of unknown as whether a host honours a hook's deny, and it is answered the same way - by running the check in a
real session, or by saying NOT PROVEN.
