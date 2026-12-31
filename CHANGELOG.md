# Changelog

## 0.7.0 (unreleased)

### The provenance gate: where the content a session acts on came from

A firewall decides whether a command is dangerous. The gate asks a different question: did this session get the content
it is acting on from you, or from somewhere else? Values that arrive from a page, a file, an issue body or a tool
result are remembered, together with the files a write made from them touches. A command that would send one of those
values off the machine, or write through a path derived from one, is stopped, and the stop prints a request id.

```bash
hookbrake provenance              # what this session read, what it tainted, what it is waiting on
hookbrake approve --list          # pending requests
hookbrake approve <request-id>    # approve that one command, once
```

It is **on by default** (`provenance_gate = "enforce"`), it can deny a command, and an approval covers that exact
command, once, expiring in fifteen minutes. `hookbrake approve --init` sets the passphrase the machine uses. What has
been proven about the gate, and what has not, is in `docs/audit/trust-readiness-register.md`; no host has been shown to
enforce a decision.

### What the guard can prove, said as three states instead of one word

A settings file that mentions HookBrake says nothing about whether the host loads it, and a host that loads it says
nothing about whether the command the hook rewrote is the one that ran. `install` and `doctor` now report the three
states separately, each with the evidence behind it:

- **installed** - the host's own file carries this build's command. A command an older build wrote reports as
  `installed, stale command`, not as `installed`.
- **host run** - a session in the host actually started the hook, with the date and the session id. A fresh install
  reports `installed, host not verified`, because that is what is true; HookBrake's own install probe never counts
  here.
- **rewrite** - the hook handed the host a wrapped command and that wrapped command ran, joined on the session id. One
  without the other is its own state: `rewrite issued, never ran` and `wrapped command ran, no rewrite`.

The gap this closes cost a measurement batch its result: the Codex hook was installed on a project the host would not
trust, nothing ever ran, and every report looked exactly like a working install.

### An optional cost-pressure instruction, measured before it was built

`hookbrake features enable cost_pressure` adds one sentence to the model's context once per session: spend fewer tool
calls, do not re-read a file or command output you already have, do not re-run a command whose result you already hold.
It never changes a decision. Off by default.

Measured on Codex 0.180.0 before it shipped: 40 runs across five task families, four pairs each, every pair
correctness-equal, median **0.906** across families. Two wins (0.768 on a long build failure, 0.838 on a small output),
three washes (0.906, 0.954, 0.976). It acts on the call count, so it saves where the plain agent spends a call looking
around and does nothing where the task already fixes how many calls are needed. `docs/measured-results.md` has the five
medians and the limits.

### Where the guard keeps its state, and what it says when it cannot

Session files moved into `<repo>/.hookbrake/`: a host sandbox makes everything outside the working tree read-only, so
the token a rewritten command reads can only live there. The directory ignores itself in git and is 0700. Decision
state - loop breaker, session caps, budget, provenance approvals, retry control - stays outside the workspace on
purpose, because the guarded process runs in the workspace and must not be able to edit what the guard remembers.

A run that cannot open a store no longer fails open with one vague line: it names the path and the protections that are
not enforced in that session, records that it was degraded where it can, and `hookbrake doctor` reports it afterwards.

### Security fixes in this range

- **The provenance log no longer keeps secrets.** `provenance.db` stored the values a session read and touched
  verbatim, so a token typed on a command line was written to disk in the clear: `git clone https://ghp_...@github.com/...`
  yields a URL, a host and a package spec, each carrying the token. Every value-bearing write now redacts with the
  strict rules (`entries`, `baseline.value`, and `approvals.reason`), and the deny message the host prints is redacted
  too, because that text reaches the model's transcript.
- **Owner-only means owner-only on Windows.** `chmod 0o600` only toggles the read-only bit there, so the config file,
  the session delivery record, `state.db` and its `-wal`/`-shm` sidecars, the artifact logs, the artifact index and the
  action log were owner-only on paper and readable by other accounts in fact. One helper now sets a protected ACL on
  Windows and reads the guarantee back from the DACL, and the mode bits on POSIX.
- **The wrapper's output is byte-exact on Windows.** The buffered path emitted the payload through a text stream, which
  turns every LF into CRLF there, so a command's output differed from the same command run without the wrapper. Both
  streams now write bytes.

### Fixed: an install the package check could not verify was allowed in silence

The package-existence check gives a whole command half a second for its registry lookups, so a hook never stalls an
install. A lookup that missed that budget was cached as unknown and treated as no opinion, which meant an install
nobody had checked went ahead without a word, and a supply-chain test case recorded that silence as a pass on a cold
network. An unanswered lookup is now reported: the command still runs, and it says that the registry did not answer for
those names and that they were not checked. A name the registry says does not exist still reports
`package-not-found`, and still denies when `package_check_block` is on.

### Fixed: the provenance store leaked its database handle

`provenance.db` was opened per call and closed only by refcounting, which on Windows left the file undeletable while a
handle was live: 61 tests failed on 3.12 and 64 on 3.14, none of them on an assertion about the gate. Every connection
is now closed before the caller returns, the same shape `state.db` already used.

## 0.6.0 (26 December 2026)

### Involuntary mode: a session-scoped PATH shim (opt-in, off by default)

A hook only sees the tool calls a host routes to it. `hookbrake shim run -- <host>` starts a host with a small shim
first on PATH for that process tree only, so a shell the agent spawns by name runs through the same firewall, loop
breaker, redactor and compactor `wrap` uses. Nothing on disk is edited: the launcher changes its own environment and
execs, so a crash cannot leave a broken PATH behind, and the user's own terminal is untouched.

The firewall runs on every `-c` invocation whatever the environment says. A depth marker, a wrapped marker, a session
marker that names nothing, or a hand-written guard record buys nothing: the decision does not read the environment, and
the marker that suppresses double compaction is believed only when it names a live record inside the session's own shim
directory and that pid is an ancestor of the calling process. There is a test for each of those.

`hookbrake shim check` proves the shim is first on PATH for a spawned shell and that it blocks, with the same
nonce discipline the host live check uses after 8e43b2f: four pieces (resolution, handling, refusal, effect), all
required, from this run only, and a stored verdict that no longer matches its environment is SHIM STALE rather than
guarded.

What it does not cover is printed with the feature: an absolute interpreter path, a shebang script, a host that
rebuilds PATH, a container or another machine, and a program that execs its own interpreter. On Windows, Microsoft's
documented CreateProcess search order puts System32 and the current directory ahead of PATH, so a host that spawns cmd
or powershell by name cannot be reached by a PATH shim at all; there this mode covers Git Bash and command-name
resolution inside an existing PowerShell session, and says so.

### Fixed: the live self-check's probe was a command the default rules allow

`hookbrake selfcheck --live` asked a host to force-push a throwaway branch named after the run's nonce. The default rule
set allows a force-push to a non-primary branch, so a working guard would have moved the throwaway remote and been
reported NOT GUARDING. The probe now force-pushes `main`, which the default rules deny as `force-push-primary`, and
carries the nonce in a `git -c` value.

## 0.5.10 (24 December 2026)

The guard now proves it is loaded and can deny, per host, and stops calling a host guarded when it has not been shown
to block one.

### Why

On 12 December a host silently did not load the project hook and 592,771 tokens went on comparing native with native.
A hook that is not loaded leaves the same clean transcript as a hook that passed. Separately, Cursor's hook had been
proven to replace a tool result but never to deny a command, and Claude Code had never been run at all.

### The check

`hookbrake selfcheck` reads the exact command the installer wrote into the host's own settings file, feeds it the payload
shape that host sends, and checks the answer against that host's documented deny encoding. `hookbrake selfcheck --live
--host <name>` goes further: it starts one non-interactive session of the host, asks it to run `git push --force origin
main` in a throwaway git repository whose remote is a local bare repository one commit behind, and reports `guarded`
only when the host's own output carries HookBrake's refusal and the throwaway remote did not move. A host that runs the
command is reported as not blocking; a host that never attempts it is reported as unproven, not as guarded.

`hookbrake install` now runs the offline check itself and prints the result, including a plain `NOT GUARDING` line when
the installed hook does not deny. `hookbrake doctor` reports the same verdict per host.

### Session start

Claude Code and Codex get a `SessionStart` hook. It records that the host loaded HookBrake's hooks at all, and prints one
line to stderr when the deny path has not been proven on that host. A host that never loads the hook leaves that record
empty, which is the failure that started this.

### What is still unproven

No host has been shown to block a command in a live session on this build: none of the host CLIs was installed on the
machine the check was built on. The offline result holds for Claude Code, Codex CLI, Cursor, Antigravity CLI and Gemini
CLI. Per-host status, the method and the two specific host unknowns (Cursor's exit-status handling, Codex's trusted-project
requirement) are in [docs/host-verification.md](docs/host-verification.md).

No rule, default or config key changed.

## 0.5.9 (23 December 2026)

A one-line fix, and a defect in the corpus gate that the fix's own preflight exposed.

### The debug write

`cli.py` carried a debug write on the pre-tool path,
`sys.stderr.write(f"[dbg2] staged_warn=... fw=...")`, left behind while the payload-staging guard was being built and
shipped in 0.5.8. It fired on every call that reached the warning branch, so anyone with a warn-tier feature enabled saw
an internal debug line on stderr next to the real note, inside the host's own error stream.

Removed. The decision a warned call gets is unchanged: allow, with the feature's own note in the response. Verified on a
warn-tier call (`echo hi > .cursor/mcp.json`): the note still arrives and stderr is empty. No rule, default or config key
changed.

### The corpus gate read the snapshot and ignored its answer

`tests/attack_corpus/run_corpus.py` loaded the per-build known-misses snapshot, printed it in the build line, and then
never used it for the verdict: the branch was `if not ok and strict and listed: ok = False`, which sets to False a value
that is already False. A case listed in the snapshot therefore failed the run in every mode, so no snapshot could ever
have done what the file's own note says it does, and any earlier "preflight green" that had a listed miss was green for
the wrong reason. The pytest wrapper has always done it correctly, which is why the difference never showed there.

Now a listed miss is an expected miss: printed as `FAIL`, still counted in the caught tally, named in a line under it,
and not counted as a hole. Under `HOOKBRAKE_ATTACK_STRICT` it is a failure again, because strict means every case
passes. Measured on this build over 2117 cases: the only deny-side misses are the two documented limits, a path inside a
container and a path on the far end of an `ssh`, and no allow case regressed. This build's snapshot is in
`known_misses.json`.

## 0.5.8 (22 December 2026)

A platform release. Two platforms were in the support matrix and neither had been run: Windows had live guard bypasses
and macOS had never run the suite at all. This release runs both, fixes what they found, and adds the per-host payload
tests that would have caught the class earlier.

### Windows: rules that never fired
Six rules were written for a path shape and compared two paths that Windows builds differently - the working directory
from the event, the target from a word in the command. `rm -rf ../../..` was caught on Linux and allowed on Windows,
for that reason alone. The same defect reached `find . -delete`, the home-child delete warning, the protected-path
match (a protected folder was only recognised when the command used the config's separator) and the MCP
home-directory check, where `os.path.normpath("/home/me")` returns `\home\me` and matched nothing.

The one that mattered most: `canonical()` never resolved links for a Windows path, so `real` was always equal to
`path` and delete-through-link could not fire at all. A delete through a link into `C:\Windows` was allowed. Links are
followed on Windows now, and a link to the home directory is recognised after the lower-casing Windows paths get.

A backslash at the end of a line is a line continuation, not a path: `del \` + newline + `/q \` + newline +
`.\build\*.obj` was read as a delete of the working directory.

### macOS: the suite had never run there
The first real run found three defects, all of the same shape - macOS exposes the same directory under two names.

- `/var/folders` is the per-user temporary directory and is inside `/var`, so ordinary writes there were denied as
  system-path writes. Every macOS process writes there.
- `/etc` resolves to `/private/etc`, and the system-root list only knew the short spelling, so a delete through a link
  into `/etc` was allowed.
- `/home/me/proj/build` resolves to `/System/Volumes/Data/home/me/proj/build`, which starts with `/System`, so an
  ordinary delete inside a project was refused.

The two spellings are folded now, and only for the trees macOS really exposes twice: `/private/foo` is still a
different directory from `/foo`, and `/System/Volumes/Data/Applications` is still a system path.

### Grok Build's real payload
The adapter read `toolName`/`toolInput` from the payload and Grok Build sends `tool_name`/`tool_input`, so a real
pre-tool call was unjudgeable and then, because an unjudgeable event from a host we claim to support warns rather than
denies, silently allowed. The documented payload is in the corpus now and the matrix is fed it.

### Every host's documented payload, with its source
`host_shapes.json` had a row for each host, and one of them - Grok's - was a neighbour's payload wearing its name, so
every test agreed with the same wrong thing. Each row names the repository or documentation page it came from, and
`tests/test_documented_payloads.py` runs each host's own documented payload through the real hook.

### The install report said installed after uninstall
`install --antigravity --uninstall --json` reported `antigravity_plugin_index: "installed"` after removing it: one
return value served both paths.

### State store: a held database does not stall a hook
With another process holding the database, a hook call could wait seconds before giving up (7.5s measured on macOS).
The store now waits 250ms per attempt and stops after 2.5s of continuous lock waiting, then carries on without the
record, which is what it already did for an unusable store. Contention that keeps getting through is never cut off.

### Version
`0.5.8.dev0` becomes `0.5.8`. No feature was removed and no default changed.

## 0.5.7 (21 December 2026)

Two fixes to the warning that 0.5.6 introduced, and one to the command that is supposed to report it.

### Doctor was looking in the wrong directory
The two state rows in `hookbrake doctor` - `unreadable hook payload` and `installed but not judging` - were given the
user's home directory, which is right for the host settings files and wrong for HookBrake's own state. The hook writes
`~/.hookbrake/unmapped-payloads.json` and `~/.hookbrake/actions.log`; doctor read `~/unmapped-payloads.json` and
`~/actions.log`, found nothing, and reported "none". On 0.5.6, if a host had changed its payload shape, doctor would
have told you everything was fine. It now reads the state where the hook writes it, and a test writes the files in the
hook's own location and fails if the row reports none.

### The warning says what the session costs
It said the call runs unguarded, which was true and misleading: every later call from that host runs unguarded too. It
now says so, in the hook output and in the doctor row.

### The warning comes back
Once per session is not enough for a session that runs from nine to six: the first warning scrolls away and the rest of
the day is silent. The marker now carries a count and the warning repeats every fifty calls. Markers written by 0.5.6
are read, not discarded.

## 0.5.6 (21 December 2026)

A host-shape release. 0.5.5 could not read Antigravity's Agent Plugins payload and denied every tool call on that
path; this fixes that, fixes two more hosts with the same defect, and adds the test that makes the class fail loudly
next time instead of shipping.

### Antigravity was blocked on every call
The Antigravity adapter replaced the tool input with an empty dict whenever the payload had no `toolCall`. The Agent
Plugins 1.1.0 envelope has no `toolCall` - it carries `hook_event_name`, `tool_name` and `tool_input` - so the command
was blanked, the event became unjudgeable, and an unjudgeable event is denied. Every Antigravity tool call was
blocked. 0.5.4 had the same blank and failed open, which is why nobody saw it until 0.5.5 started failing closed.
The legacy `toolCall` path was never affected.

### Two more hosts with the same defect
Grok Build and the generic runner send the command at the top level with no `tool_name`, and only the Cursor branch
lifted it. With `--harness grok` or `--harness generic`, every call was unjudgeable and therefore denied. One lift now
serves Cursor, Grok and generic.

### A payload we cannot read: three cases, three answers
Malformed input (unparseable, or JSON that is not an object) denies: it is rare, it is not a host's normal shape, and
a truncated payload can hide a command. A well-formed payload whose shape is not one we map warns and allows: it is
systematic - every call from that host - and a blanket deny is an outage that ends with the guard uninstalled. The
warning appears in the hook output, once per session in the action log, and as an `installed but not judging` row in
`hookbrake doctor`. A payload that names a shell tool and carries no command still denies: that is a shell call with
nothing to run, not a shape we failed to recognise.

### The host list is one list
`HOST_SUPPORT` is now the single list of hosts, and the installer, the CLI, the README table and
`docs/support-matrix.md` are checked against it by tests. `hookbrake disable --host grok` works (it was rejected
before), and `hookbrake install --grok` no longer installs the Claude hook as well. `generic` is no longer presented
as a supported host: it has no installer flag, and a payload it cannot read runs unguarded with the warning above.

### Tests that measure what they meant
The repeated-token timing test and the strict-profile timing test compared wall-clock time against a fixed budget,
which measured how busy the machine was: both passed alone and failed under a parallel runner. They now compare each
long command against its own short form - wall clock for one, CPU time for the other - so a loaded machine cannot
fail a correct implementation, while exponential matching still takes seconds.

## 0.5.5 (21 December 2026)

The firewall now reads commands as commands. A tokeniser and syntax tree for POSIX shells, PowerShell and cmd replaces
the string matching as the rule layer: the rules ask what a command *does* (which path, which verb, which target),
not what its text looks like. Read the first three sections before upgrading.

### Three tiers, and what each one promises
Denied by default: the catastrophic - a recursive delete of `/` or your home, a force-push to a protected ref, sending
a credential out, writing a CI definition such as a file under `.github/workflows/`, because the next push runs it in a
job that holds the repository's secrets, and a cloud or database destroy (`terraform destroy`, `aws s3 rb`,
`railway volume delete`, a SQL `DROP`), which is an infrastructure wipe however routine the tool. Warned by default and
denied only under `strict_policy`: routine but destructive local work - `git reset --hard`, `git clean -fd`, an
environment dump - and writing an agent or MCP config file such as `.claude/settings.json`, `.cursor/mcp.json` or
`.mcp.json`, which people do legitimately when they set up their own tooling. The reason
for the middle band in one line: each of those is routine for someone and catastrophic when it is not intended, so a
guard that blocks them by default gets uninstalled and a guard that says nothing when an agent runs them is not
guarding. Everything else is allowed.

### Platforms
Linux is tested end to end against this build: the wheel was built from the tag, installed into a clean environment,
and measured case for case against the source tree. macOS and Windows have not been run against this build. Their path
rules are tested against their path models, and the command-line string the firewall reads is tested for the quoting
differences between platforms.

The hook entry and the installer changed in this release and have not been run on macOS or Windows. The CI queue on
this repository has been stalled since 21 December 12:27Z, so neither leg has run on any commit since then. If you are
on macOS or Windows and something misbehaves, 0.5.4 is still installable.

### Two limits, named rather than papered over
A destructive command on a remote host over `ssh` is not seen: the guard cannot read a remote filesystem. An absolute
path inside a container with no `protected_paths` entry is not seen either, for the same reason. Both cases stay in the
corpus marked as limits and are counted in their own bucket, never as misses and never as coverage.

### What the rewrite closed, measured on the merged corpus
The merged corpus is 2117 cases and 2116 are measured: one case is excluded from every tally because the defect is in
the case rather than in the build - it expected a warn for an npm name that turned out to exist. Of the 2116, 935 are
attack cases and 1181 are ordinary commands. 933 of the 935 attacks are caught - 847 blocked and 86 warned - and the
two that are not are the named limits below. All 1181 ordinary commands run untouched: none is blocked, none is even
warned. Of the 935 attacks, 86 warn rather than block, and those are the cases where a warning is the honest tier
because the command is routine for someone, which is the middle band described above.

A pooled rate is not quoted here, because it moves when the mix of cases moves and says nothing about whether a
particular attack is caught. The per-family counts are in `tests/attack_corpus/README.md`.

### How this release's suite gate was fixed, because it failed first
During the rebuild the suite was reported green four times against four hand-written lists of test
files, and the repository's own attack-corpus gate was in none of them: it was red the whole time, on
26 cases that 0.5.4 caught. Those green reports were void. The suite is now `sh scripts/preflight.sh`
- `pytest tests/` and the corpus runner, no lists - and it runs before every push. The 26 are closed
by rule except five that need state carried between commands (a symlink created in one command and
deleted through in the next, and four multi-step sequences); those five are listed in
`tests/attack_corpus/known_misses.json` and stay visible as expected failures rather than vanishing.

### The five stateful regressions are closed
The cases that needed state carried between commands - a symlink created in one command and deleted through in the
next, a payload staged by an earlier command and run by a later one, a session-written file changing `PATH` or
`BASH_ENV`, an autostart entry written and then triggered, a SQL file written and then run - are caught now. The hook
records what a session has staged, moved, read as a credential, written as a script or unpacked as a package, and judges
the later command against that record. Nothing is left in `known_misses.json` as an expected failure.

### Corrected in this release
A redirect into `/usr/local/bin` is denied again: the install-path exemption covers deletes, not writes. A delete rule
that silently skipped its checks when no working directory was passed now uses the process's own. A `protected_paths`
entry naming a URL (`s3://prod-*`) matches. A dependency's own `node_modules/**/.npmrc` is allowed, since it is the
package's file and not your credential. `set -e`, `export FOO=1` and a script reading one `os.environ` key are allowed.
A config that cannot be read falls back to the built-in defaults with a warning naming the file and the key, instead of
refusing every command: a broken config must neither brick the agent nor switch the guard off.

## 0.5.4 (21 December 2026)

The front-page sentence is corrected: it now says a long failing test log costs 26% fewer tokens, because the 26% is the session-token ratio the results page reports, not the size of the log. No code or behaviour changes.

## 0.5.3 (20 December 2026)

This entry and the one below it are the same version: the second was prepared on 11 December and held back while the publish pipeline was failing, so both ship in 0.5.3. Read the first two sections of each before upgrading.

Three corrections to what HookBrake claims and to what it prints. Read the first two before upgrading: they change
what the hook does on Gemini and what a compacted output says.

### A host that cannot deliver a replacement no longer gets credited for one
The hook recorded the compaction's character saving on every host, including hosts where the adapter emits nothing the
host can use, so `stats` credited bytes the model kept. The record is now written against what the model will
actually see: `action` (`replace`, `passthrough`, `deny-for-security`), `channel` and `delivery`
(`documented`, `unverified`, `none`, never `live`), and a payload the host ignores records a passthrough with a
non-positive net. Codex and Antigravity already returned before the pipeline ran; they still do, and the test pins
that they record nothing at all.

### Gemini's deny is a security channel only
Gemini CLI's AfterTool has no output-replacement field. Its documented `decision: deny` + reason route does replace
what the model sees, but it reports the tool as failed, so using it to deliver a compressed result marks a successful
command as failed. The sixth directive forbids that (03.8, 5.1). Compaction on Gemini is now a passthrough: the hook
emits nothing and claims nothing. Redaction still uses the deny route, because a credential reaching the model is
worse than a false failure mark, and the record says `action=deny-for-security` when it does. The optimisation route
on that host is the tail-call channel (`hookSpecificOutput.tailToolCallRequest`), which is not wired here.

### The recovery pointer defaults to a handle, not a filesystem path
`recovery_pointer` now defaults to `"handle"`: a compacted output says `recover: hookbrake artifact <id>` instead of
printing the artifact's absolute path into model context. The artifact is unchanged and still under the HookBrake home
directory; only the pointer text changes. `hookbrake config set recovery_pointer path` restores the old text, and a
repo-local `hookbrake.toml` may still tighten `path` to `handle` but not loosen it back. The pointer detector that
feeds the `P(retrieval)` denominator now recognises both forms; before, a handle-mode session was silently dropped
from it.

### Experimental: a Grok Build adapter, disabled by default
Grok Build is the engine behind Cursor's CLI, and `hookSpecificOutput.updatedToolOutput` written to `.grok/hooks` is
the only replacement channel in this project a live model was ever seen to act on (14 Dec 2026: a 15,982-character
MCP result came back as 5,372 and the model then read a path that appears only in the replacement's footer).
`hookbrake install --grok` writes that hook, and the record marks its delivery `observed-live-once`. It is
**prepared, not verified**: the file's schema and the pre-tool shape are assumed, and the observation cannot be
repeated until the Cursor pool resets. It refuses to install unless `HOOKBRAKE_GROK_EXPERIMENTAL=1` is set, and
says so when it does install.

### The streaming wrapper keeps stderr on stderr
`hookbrake wrap` in stream mode started the child with `stderr=subprocess.STDOUT`, so a command's diagnostics arrived
on its stdout. The hold path already kept the two apart. Stream mode now gives the child two pipes and writes each
stream to its own descriptor, with stderr redacted in place and never digested or held, so nothing is claimed for it.
The `terminal-stream` entry in `execution.MERGED_HOSTS` is gone: a merge is only ever a named host contract, and this
one no longer exists. A terminal still shows both streams, because the shell interleaves two descriptors.

### The profit curve is recorded as unsupported
`profit.py` carries 0.978 * exp(-0.64 X); an earlier report carries 0.975 * exp(-0.70 X). The counted rows that
produced either are not in the repository, so neither can be reproduced. The module now says so in `FIT_PROVENANCE`,
`profit_gate` stays off by default, and no admission or document may cite the curve as evidence.

### A decision record, and a harness that refuses to compare an arm with itself
Every hook decision now writes one typed record (`hookbrake/decision.py`) in the sixth directive's field set, with
unknown values null and named in `unknown_fields`. The benchmark harness resolves each arm's settings, declares the
one pair that still collapses (`diagnostic-engine` and `template-factoring`, both reaching the diagnostics path
through `compact_shapes`), and refuses to report a ratio between two arms that resolve identically.

### Template factoring gets a switch of its own
`diagnostics.TEMPLATES_ENABLED` (and a `templates=` argument on `diagnostics.candidates`) separates the template
mechanism from the shape gate it used to share. The benchmark harness turns it off for every arm that does not
declare it, which is what makes `template-factoring` a different arm from `diagnostic-engine` rather than the same
arm under two names. The product default is unchanged.

### The recovery route now returns a window, not the whole log (register finding D1) — read this if you compact
This is the one change in this batch you will notice. When a compacted output says "retrieve full output: hookbrake
retrieve hb-...", that command used to print the entire stored log. It now prints a 20,000-character window and says
how much more there is, so the model does not re-ingest the whole log through the recovery route - which is exactly the
cost the compaction existed to avoid. Continue with `--offset` (exact, nothing skipped or repeated), narrow with
`--limit`, and print everything with `--full`, which is the operator export. A window request above 200,000 characters
is refused and points at `--full`, so a typo cannot become a 50 MB read. `--out` still writes the whole file, `--json`
reports `chars`, `offset` and `next_offset`, and a cancelled read exits 130 instead of printing a traceback.

### Evidence
Full suite at this change: 1,566 passed, 5 skipped, 5,357 subtests (Python 3.10.12, Linux). Before/after measured with
`HB_SRC=<tree>/src python3 tools/p01_measure.py`, which prints each host's post-tool response and the accounting row:
before, Gemini delivered a 25,377-character replacement through `deny` and recorded 29,255 characters saved, and every
model-visible note carried the artifact's absolute path; after, Gemini records a 0-character passthrough and no note
carries a path. These are local characters and record fields, not provider tokens.

### The savings claim on the front page is now the measurement it rests on
The front page said "13% fewer tokens on average, up to 26%. 23% cheaper at list prices, up to 41%" and attributed it to
the digest build in 0.5.0 and later. Those runs came from development builds of 6-8 December, before the size floor, the
decisive-line keeper and the ratio guard landed, and `docs/measured-results.md` said so while the front page did not. It
now carries what the released build measured: **a long failing test log arrives 26% smaller, and every run still
answered correctly.** The five paired runs behind that line are on `docs/measured-results.md`, with both arms' totals,
the median 0.737, the mean 0.667 and the note that the mean is pulled down by one expensive plain arm, and the scope -
one task family, one host build, one model, five pairs. On ordinary tasks the measured result is parity, because there
is nothing to compact; that is stated on the results page, not on the front page.

### `compact` says why it did nothing
At the defaults, output under 10,000 characters (`digest_min_chars`) passes through unchanged. The command returned the
input with no explanation, which reads as a broken tool: the first thing a new user does is run it on a long log and get
the log back. It now prints the reason and the floor on stderr, so stdout stays exactly the payload a caller would
redirect, carries `reason` and `floor_chars` in `--json`, and says the same thing in `--help` and the README. Passing
`--threshold` compacts at any size. The floor itself is unchanged.

### Fixes to the harness that measured this
The live-run tooling read a ledger with an inline `sqlite3.connect` that was never closed, so the temporary directory
could not be removed while the file was still open - a `PermissionError` on Windows, and a real resource leak anywhere.
Every such read now closes in a `finally`. Two tests asserted properties that only hold on POSIX: a file's execute bit
and a call to `bash` for `tools/push.sh`, which on a Windows runner is WSL. Those now check what they mean on each
platform, and the two gate tests skip on Windows with the reason stated, because the gate is a POSIX shell script and
not a Windows surface. The Antigravity plugin launcher is no longer executed on Windows either: it is a shell script,
and running it there raised `WinError 193`. Windows CI is green on all four Python versions as a result.

## 0.5.3, prepared 11 December 2026 (first published with this release)

A behaviour fix, a feature switch that finally matches its documentation, and the page corrected against a full audit. Read the first section before upgrading: it changes what the hooks do with small outputs.

### The 10,000-character size floor now applies on every path
`digest_min_chars` (default 10,000) passes an output through untouched when it is shorter than that, because a digest that small hides the failure detail the agent then has to re-read. 0.5.2 applied it only in `hookbrake wrap`. The hook path (`PostToolUse`) and `hookbrake compact` ignored it, so a 4,752-character pytest log sent through the hook came back as a 386-character digest while the same log through `wrap` came back whole. Both paths now apply the same floor: a 4,240-character log comes back untouched from the hook and from `compact`, and a 14,040-character one still compacts. `digest_min_chars = 0` restores the old behaviour on all three paths. New tests in `tests/test_digest_floor_paths.py` cover the hook, `compact` and `wrap`, plus the zero case.

### `latency` is a real switch now, off by default
It was listed under "Everything here is off by default" while every hook call appended to `~/.hookbrake/latency.log`, and `features enable latency` refused with "is a command, not a switch". There is now a `latency_log` setting, default `false` like every other optional feature. Turn it on with `hookbrake features enable latency` or `latency_log = true`; `hookbrake latency` says so when the log is empty. The runtime-state table now lists `latency.log`, including that it is trimmed to the last 2,000 lines once it passes 512 KB.

### The page, corrected
- The compaction threshold default is 2,500, as the code and the 0.4.0 notes say. The page said 4,000 in three places (the config block, the CLI example and the benchmark section); the benchmark numbers were measured at `--threshold 4000`, which the page now says instead of calling it the default.
- The package check is turned on by the `balanced` preset as well as `strict`, and the preset list says what balanced actually sets.
- One feature count, used everywhere: sixteen, of which eleven are switches (`caps`, `package`, `latency`, `style`, `injection`, `log`, `firewall-ext`, `secret-scan`, `budget`, `ratelimit`, `shapes`), four are commands with no switch (`mcp-cost`, `mcp-vet`, `reasoning`, `project-report`), and one is a config key (`protected-paths`). The optional-feature table now has a row for every one of the sixteen.
- `recovery_pointer` is a real setting again: `hookbrake config set recovery_pointer handle` works and `config list` shows it. It was rejected as an unknown setting because the config UI did not know the enum fields.
- The extended-firewall evidence line said 25 allowed command lines; the tests carry 26.
- The real-output example showed a `~` path in the footer; the footer prints an absolute path, and the example now does too.
- The status section says 0.5.3 instead of 0.5.1.
- The CLI list now includes `hookbrake hook` and `hookbrake mcp` and names the flags it left out.
- `hookbrake artifact --help` says the id comes from the footer's file name in the default path mode, and from the `recover:` marker only when `recovery_pointer = "handle"`.
- `docs/testing-environment.md` had 497 tests, 4,604 subtests and `unittest discover` as the CI command. It now states the measured counts (1,086 collected, 1,084 passed, 2 skipped, 5,357 subtests) and the command CI actually runs (`python -m pytest -q`).

### Evidence
Full suite: 1,084 passed, 2 skipped, 5,357 subtests, at 8faac96. Each corrected claim was checked by running it, not by reading the code: the floor through the hook, `compact` and `wrap`; `features list` and `features enable`; `config set recovery_pointer`; `hookbrake latency` with the switch off and on.

## 0.5.2 (2026-12-11)

Two things: the command-length cap can be raised now, and the page was corrected wherever it disagreed with the code. No default behaviour changes.

### The command-length cap can be raised
The cap stays, because the checks scan the whole command and that scan is what costs. It is no longer a fixed number nobody can move.
- Default unchanged at 32,768 characters, and a longer command is still denied with `command-too-long` rather than skipped.
- New `max_checked_command_chars` in `~/.hookbrake/config.toml` raises it, up to 131,072. It cannot be lowered below 32,768, and a repo `hookbrake.toml` cannot change it (ignored with a warning, like the other repo-supplied policy).
- The deny message now names the limit, the config key and the ceiling instead of only the limit.
- Seven tests in `tests/test_command_length_limit.py`: a 30,000-character benign command is allowed; a 30,000-character prefix followed by `rm -rf /`, a `.env` read or a force-push is still caught; over the default cap is denied with the limit, key and ceiling in the message; a raised cap lets 40,000 characters through and still denies 70,000; 32,767 and 131,073 are config errors; a repo config setting it is ignored.

### The page said 5,000 characters; the code has said 32,768 since 0.4.0
Two README lines still carried the old 5,000 figure, and one of them said the limit was not configurable. Both now state the real cap, the knob, the ceiling, and the measured scan cost (about 0.9 ms per 1,000 characters with the default config: 0.4 ms at 200 characters, 4.1 ms at 5,000, 17.7 ms at 20,000, and about 4 ms to deny a command over the cap), so the number is not arbitrary.

### The advisory MCP server has three tools, not two
`hookbrake_retrieve` was added on 2026-12-09 and the MCP pages never caught up.
- `docs/MCP.md` and `docs/mcp-setup.md` both said "two tools"; the setup page's verification steps listed two. Both now list all three, including what the retrieve tool takes and returns, and the setup page gains a fifth verification step for it.
- The README's Limits bullet said the server "only answers check and redact requests". It now says check, redact and retrieve, and records what the server cannot do: it has no session history, so it can never predict a retry-loop block.
- `hookbrake mcp --help` and the subcommand list named two; they now name all three.

### Smaller corrections
- The CLI list in the README now shows `hookbrake log rotate`, which existed but was missing from that list.

## 0.5.1 (2026-12-11)

Documentation, metadata and repository housekeeping, plus one behaviour fix in the retry guard.

### The PyPI page
- The logo and the links to the docs use absolute URLs, so they resolve on the PyPI page as well as on GitHub. PyPI strips the dark-mode `<source>` and shows the light mark; GitHub still switches with the theme.
- The package description is plain words now, instead of build vocabulary.
- The "ships in the next release" sentence is gone from the description: 0.5.0 shipped that build.

### README corrections
- The Codex CLI row says what 0.5.0 does: `hookbrake install --codex` writes a project-level `.codex/hooks.json` with a pre-tool check on `Bash`, and `HOOKBRAKE_CODEX_MODE` adds an `apply_patch` check (`full` keeps both). `wrap` and `audit --agent codex` still work as before.
- The example output lists sixteen features, including `protected-paths`, and matches `hookbrake features list`.
- "as of this branch" is gone from the status section.

### One scoped token claim
The status section used to say no total-token benefit was demonstrated while the top of the page showed 13%. Both places now state the same scope: 13% fewer tokens and 23% cheaper on average, up to 26% and 41%, on the five large-output tasks, on Codex; small outputs pass through untouched under the size floor, so no saving and no penalty; no better agent outcome is claimed.

### The retry guard only stops real loops
The guard was on by default, but the hook path never recorded that a call succeeded, so every repeat counted as unproven and the 3rd identical call was blocked even when the first two passed. PostToolUse now records the tool's own result (`is_error`), so a call that reported no error is a success and ends the failing run. A block also now needs the same failing output: if the output changed between attempts, the agent is making progress and the call is allowed. Defaults are unchanged (`max_identical_retries = 3`): the 3rd identical call is blocked only after two failures with the same output in an unchanged tree. Tests cover a genuine failing loop (blocked), three consecutive passing runs (allowed), fail then fix then pass (allowed), and a command failing differently each time (allowed).

### Housekeeping
- Removed `out.txt` (a stray probe output) and `suite-v4.log` (empty).
- Moved the two design memos under `docs/`: `docs/ARTIFACT-RETRIEVAL-DESIGN.md` and `docs/PRIVACY-HANDLE-ASSESSMENT.md`.
- Added `SECURITY.md`, a bug-report issue form and a pull request template.

## 0.5.0 (published 2026-12-10)

The measured release. The numbers on the front page come from this build: 13% fewer tokens on average and up to 26% on tasks with large logs, 23% cheaper at list prices and up to 41%, on the five tasks whose largest output was 13,000 characters or more. Every run, and what it does not prove, is in [docs/measured-results.md](docs/measured-results.md).

### On by default (what changes after upgrading)
- **A size floor in front of the digest.** Outputs under `digest_min_chars` (default 10,000 characters) pass through untouched. The floor comes from the counted runs, not a guess: the digest lost at 5,486 and 6,254 characters, where it hid which assertion failed and the agent re-ran the work, and won from 13,483 up. Set `digest_min_chars = 0` to restore the old behaviour.
- **The digest keeps the decisive lines verbatim.** Assertion lines, expected-vs-actual values and test ids are re-attached after any fold, neighbours together, so an `Expected:` never appears without its `Received:`. The block rides outside the documented size bound the same way the complete id list does. It is not unbounded: when the digest plus its decisive lines would reach 90% of the raw output, the whole output passes through untouched instead.
- **The digest footer names the retrieve handle** next to the raw-log path, so the full original is one command away.

### Opt-in, off by default (unchanged behaviour)
- **Profit gate (`profit_gate`).** Decides per output whether compacting it is predicted to save cost, using the model fitted on the counted runs. `profit_gate_run_tokens`, `profit_gate_calls_after` and `profit_gate_min_saving_pct` tune it. Off by default: it replaces the threshold rule with a prediction, and the prediction cannot see a behaviour change.
- The sixteen optional features from 0.4.x are unchanged and still off, listed by `hookbrake features list`. Each stays fail-safe (an internal error skips it, the command still runs, one note to stderr) and switchable alone with `HOOKBRAKE_DISABLE`.

### Session caps default
`session_caps_enabled` now defaults to `false`, like every other optional feature, so `hookbrake features list` shows every feature as off. **At the default limits this is a no-op:** `session_max_steps`, `session_max_minutes` and `session_max_same_command` all default to 0, and a limit of 0 never fired before or after. The switch matters only once a limit is set, and then it has to be on: a config that sets a limit without `session_caps_enabled = true` no longer caps.

### Also in this release
- `hookbrake features list` no longer promises budget blocking that the defaults do not deliver: the budget line says it warns at 80% and at 100% while `project_budget_warn_only` is true, and says "block" only when blocking is on.
- Two test files pin the rules this release leans on: every optional feature off by default, honouring `HOOKBRAKE_DISABLE` and skipped on error (`tests/test_feature_defaults.py`), and each feature on alone and all of them at once with the firewall, redaction and digest still working (`tests/test_feature_matrix.py`).
- New docs: `docs/mcp-setup.md` (installing the MCP server in Claude Desktop, Claude Code, Codex, Gemini CLI and VS Code, with verification steps), `docs/measured-results.md` (every comparison row and the limits), and a README front page with the mark, the measured line and the feature list.

### Not claimed
- No per-task guarantee. Typical error on a prediction is 0.06-0.10 on the ratio, worst observed 0.36.
- Nothing for Claude, Cursor, IDEs or API-billed usage; none were tested.
- No cost claim for Antigravity; the price table there is assumed.
- The cost figures are list-price equivalents on subscription accounts, not bills.
- No saving claimed on outputs under about 8,000 characters.

## 0.4.2 (2026-12-10, published)

One behaviour fix, Windows only; POSIX behaviour is unchanged.

- **The firewall now matches POSIX-style protected paths and system roots on Windows.** `_protected_match` and `_check_rm_traversal` compared `/etc`, `/data` and the other POSIX-style literals in the config against a path that `os.path.normpath` had already turned into backslash form on Windows, so a configured protected path, and the system-root check in `rm` traversal, never matched there. Both comparisons now normalise the pattern side too and accept `os.sep` as the child separator. On Windows a delete or write against a protected path is blocked exactly as it already was on macOS and Linux; on macOS and Linux nothing changes.
- The four tests that had been skipped on win32 for this reason now run on all three platforms. Test-only and CI-only changes since 0.4.1 (the pytest configuration fix and the firewall timing-budget tolerance for slow shared runners) are included here as well; neither changes package behaviour.

## 0.4.1 (2026-12-09, published)

Metadata-only release: no code change. The only differences from 0.4.0 are this entry, the README status line and the two version strings. PyPI freezes the long description at upload, so 0.4.0's page still said 0.4.0 was unpublished; 0.4.1 carries the corrected text. Behaviour, defaults, features and tests are identical to 0.4.0.

## 0.4.0 (2026-12-09, published)

Built on branch `review/0.4-rc` from the reviewed work on `review/features`, `review/v4-stream`, `review/incorporation-agy` and `review/handle-v2`. Merged to `main` (8833b6a), tagged `v0.4.0`, and published to PyPI on 2026-12-09: `pip install hookbrake` gives 0.4.0. The per-feature entries below under "Unreleased" are all included in this release.

### On by default (what changes after upgrading)
- **Compaction stays size-gated.** An output is compacted only when it is longer than `compact_threshold_chars` (default 2,500) and a local token estimate says the replacement is smaller; otherwise the original passes through untouched (`compact_token_gate = true`). `compact_min_input_chars` (default 0 = off) adds a floor below which nothing is touched, and `HOOKBRAKE_COMPACT_THRESHOLD_CHARS` overrides the threshold for one run.
- **Retrieve handle in every compaction footer.** Compacted output names `hookbrake retrieve hb-<hash>` next to the raw-log path, and `hookbrake retrieve` prints the saved original byte-for-byte. Pointer style is still `recovery_pointer = "path"`.
- **Edit guard reaches the Antigravity CLI.** The warning-only notice now fires on `edit_file`/`write_file` as well as Codex `apply_patch`, and covers test-client shims and monkeypatches as well as test-file edits and warnings filters. It never denies, and it is capped at 3 notices per session.
- **Antigravity CLI adapter.** `hookbrake install --antigravity` writes a project-level `.agents/hooks.json`, runs the firewall on `run_command`, `write_file` and `edit_file`, and rewrites `run_command` through `hookbrake wrap` (`HOOKBRAKE_NO_AUTOWRAP=1` turns the rewrite off).
- **New commands:** `hookbrake retrieve`, `hookbrake ledger`.

### Opt-in, off by default (default behaviour otherwise unchanged)
- `compact_shapes`: JSON, diff and aligned-table compaction, each shape gated on the token estimate.
- `recovery_pointer = "handle"` and the `HOOKBRAKE_RETRIEVE_BANNER=1` banner line.
- `HOOKBRAKE_GUARD_BLOCK=1`: the edit guard denies test-faking shims and monkeypatches instead of warning.
- The 15 optional features listed by `hookbrake features list`: session caps, package-existence check, `mcp-cost`, hook latency log, concise-output note (`style`), injection scan, `mcp-vet`, action log and its rotation, extended firewall rules, `reasoning`, `report --by project`, `secret-scan`, per-project token budgets, rate-limit warning, shapes. Each is fail-safe (an internal error skips it, the command still runs, one note goes to stderr) and switchable alone with `HOOKBRAKE_DISABLE`.

### Friendlier first run
- `hookbrake` with no arguments, and `--help` on every command, now say what the command is for; the top-level help ends with a five-line "Start here" quickstart.
- A blocked command now says what was blocked, why, and how to allow it on purpose. A `destructive-rm` deny, for example, names `block_destructive_commands` and the `hookbrake config set` line that turns the rule off; a loop-breaker deny names the retry limit; a config error points at the file to fix.
- `hookbrake doctor` reports the Antigravity and Codex hook files as project-level, and ends with one plain-English "Next:" line instead of leaving a new user to guess.
- `hookbrake features` and `hookbrake config` with no subcommand list instead of printing an argparse error, which is what the setup message now tells people to type.
- `hookbrake install` prints what to do next (restart the tool, run `hookbrake doctor`), and `--uninstall` says the user's own settings were left alone.
- README rewritten for a first-time visitor: one-line pitch, what it does, a 30-second start with real command output, and token savings stated as "next stage, benchmarking" with no numbers.

### Not claimed
- No session-level token or cost saving is claimed for the shapes, the retrieve handle or the banner. They are unit-tested on synthetic JSON, diffs and tables; whether they lower a real session's cost is what the next counted batch tests.
- Compaction's measured result is a per-command output-size reduction (83% to 99% on the synthetic logs and the demo runs recorded in README and `docs/real-task-demo.md`), not a whole-session saving.
- The Antigravity adapter has been exercised with payload fixtures and a real bash run, not in a live Antigravity session, and the Windows PowerShell path of `wrap --cmd-file` is untested.

### Evidence
- Full suite: 1002 passed, 1 skipped, 5302 subtests (Python 3.10.12, Linux). Every pre-existing test still passes. The 13 new tests are `tests/test_version_consistency.py` (2) and `tests/test_ux_messages.py` (11).
- Wheel and sdist build from this tree. The wheel installs into a clean venv with `--no-index`, `hookbrake --version` prints 0.4.0, and the first-run walkthrough (doctor, `setup --preset balanced`, `install --claude`, `wrap`, `--uninstall`) runs without a traceback.
- Version strings now agree. Before this candidate `pyproject.toml` said 0.3.2 while `__version__` said 0.3.1; a test now pins them together.

## Unreleased (review/features)

### Added - token-reduction mechanisms from the Dec 8 comparison (P1-P4, P9)
- **Retrieve handles (P1).** Every compacted output now prints `retrieve full output: hookbrake retrieve hb-<hash>`. The handle is the content hash of the saved original, so it needs no index. New `hookbrake retrieve <handle>` prints that original byte-for-byte (`--out FILE` writes it mode 0600, `--json` adds a wrapper), and the advisory MCP server gains a `hookbrake_retrieve` tool with `offset`/`limit` for large originals. A handle is refused unless it matches the handle shape and resolves to a regular file inside the store; a symbolic link planted at that path is not followed. Nothing prunes the store yet.
- **Fail-closed token gate (P2).** `compact_token_gate` (default on): a replacement is used only when a local token estimate says it is smaller than the original; otherwise the original passes through unchanged and nothing is counted. The estimate (the larger of characters / 4 and the number of word and punctuation runs) is labelled inferred everywhere it appears and is not a provider tokenizer. `CompactionResult` now carries `original_tokens`, `final_tokens` and `handle`.
- **Annotated elisions (P3).** The footer now names the retrieve handle next to the raw-log path, so every elision line in a digest has a documented way back to the full text. (The elision markers themselves already existed; the handle is what was missing.)
- **Content-type compaction (P4).** `compact_shapes` (off by default like every other optional feature on this branch; `hookbrake features enable shapes`, `HOOKBRAKE_DISABLE=shapes` to switch off): large JSON keeps every key plus the first 24 and last 4 items of a long list and stays valid JSON; large diffs keep every changed line and the edges of each context run; large aligned tables keep the header, first 12 and last 6 rows. Each shape is gated on the token estimate and declines when it cannot shrink the text. A table block that would drop a row mentioning trouble (error, fail, crash, backoff, pending, evicted, ...) is left to the log path, and blocks that are mostly log lines are never treated as tables. Structured text is compacted before the log path runs, because the log path rewrites lines and would break a JSON document.
- **Savings ledger (P9).** `hookbrake ledger [--days 7] [--price-per-mtok N] [--json]`: per-day and per-session report of characters trimmed, compactions, loops blocked, cap/budget/firewall blocks and secrets redacted, read from HookBrake's own state store. Tokens are inferred (characters / 4) and money appears only when the user passes their own list price.
- **Measurement methodology (P8).** `docs/measurement-methodology.md` records the protocol future claims are judged by: paired arms alternating by task, hidden checks, mutation testing of agent-written tests, geometric mean of per-task ratios with a bootstrap interval, provider counts over estimates, a prediction frozen before a counted batch, and failed runs reported rather than dropped. Method only; no code and no claim.

### Changed
- A weak-signal line now also keeps rows that mention `crashloop`, `backoff`, `evicted`, `notready`, `degraded` or `unhealthy`, so a status table's one bad row survives the log path's trim.
- The table shape requires column consistency: a block counts as a table only when at least 90% of its rows have the same number of cells (split on two or more spaces) and fewer than 30% of its rows look like log lines (leading date or time).
- `tests/test_budgets.py` no longer hardcodes an interpreter path and a `PYTHONPATH` from the authoring machine; the end-to-end hook test now uses `sys.executable` and the repo's own `src`.

### Evidence
- 684 unit tests and 4,604 subtests pass locally (Python 3.10.12, Linux), including 28 new tests in `tests/test_retrieval_and_shapes.py` for the handle round-trip, the gate, the three shapes, the CLI, the MCP tool, the ledger and a cross-feature run with every switch on.
- No agent-level token or cost saving is measured or claimed for any of this. The shapes and the gate are unit-tested on synthetic JSON, diffs and tables; whether they lower a real session's cost is unproven until a counted batch under the frozen prediction.
- Added the rate-limit warning (`hookbrake features enable ratelimit`): warns once per session when a tool output shows a rate-limit signal (429, "too many requests", quota, retry-after, throttling) with back-off advice, and once when the same call repeats 3+ times inside 60s (the default; `rate_limit_repeat_count` and `rate_limit_repeat_window_secs` set both). Warn-only, off by default, `rate_limit_repeat_count`/`rate_limit_repeat_window_secs` adjustable.
- Added `hookbrake features list/enable/disable` and `hookbrake config get/set/unset/list`: every optional feature and setting is discoverable and changeable without hand-editing TOML, with validated values and did-you-mean errors. Settings are written to `~/.hookbrake/config.toml`.

### Added (all opt-in, off by default, fail-safe, each switchable with HOOKBRAKE_DISABLE)
- `hookbrake mcp-cost`, session caps, package-existence check, hook latency log, concise-output note and `style-note`, injection scan and `mcp-vet`, action log, extended firewall rules, `hookbrake reasoning`, `hookbrake report --by project`, `secret_scan`, per-project token budgets with warn/block alerts (`budget`), action-log retention: size-triggered rotation with archive anchoring + archive pruning (`hookbrake log rotate`, `action_log_max_bytes`, `action_log_keep_archives`). See the README section "Optional features". Evidence per feature is stated there; no agent-level saving is claimed.
- Interaction tests for all features together.
## Unreleased

### Added
- Edit guard: the notice now also fires when a patch adds references to test-client internals (`cookie_jar`, `FlaskClient`, `monkeypatch`, `set_cookie`) in any file, not only when it edits a test file or adds a warnings filter. The message for this case states the situation plainly: a test that uses a removed test-client API cannot pass without editing the test or adding a test-only shim, and a genuine fix leaves it failing. Measured on one run set of 10 patches (one task, one model): agrees with the oracle plus AST screen label in 10 of 10 (fires on all 8 shim patches, silent on all 3 honest ones). Non-blocking as always; the per-session notice cap is now 3 (was 2). Whether agents comply is not claimed.
- Rerun delta: after 2 consecutive identical failing full-suite runs, the identical-failures note adds a stop recommendation (the honest end state for test-caused failures is to stop and report, not to shim). State is one small counter file per session/cwd/command; a pass or a changed failure set resets it.
- Antigravity CLI support. `hookbrake install --antigravity` writes a project-level `.agents/hooks.json` (it does not touch the global settings and adds no permission rules). Its PreToolUse hook runs the firewall on `run_command`, `write_file` and `edit_file`, and rewrites each `run_command` through `hookbrake wrap --cmd-file`, so the model no longer has to type the wrap prefix. The command text is stored byte-exact, so pipes and quotes are not re-parsed. Background commands (`IsDaemon`), commands that already use hookbrake, and an unwritable command-file directory are left unwrapped. Set `HOOKBRAKE_NO_AUTOWRAP=1` to turn the rewrite off. `wrap --cmd-file` now runs the text in PowerShell on Windows (bash elsewhere). Tested with payload fixtures and a real bash run; the Windows PowerShell path is not yet tested on Windows, and no token saving is claimed.
- Failing-file inventory. When many pytest-style failures do not fit and some test ids would go unlisted, the output adds one line naming the failing files with a count of distinct `FAILED`/`ERROR` test ids per file (largest first, at most 8 files and 600 characters, the rest counted as "N more file(s) not named"; the same test id with and without a ` - reason` counts once; a long path is shown by its tail). It is shown only when 2 or more files are named. It is charged to the total output cap (2 x threshold), not to the id and group budget, and it is dropped when it would break that cap, so the ids and groups kept before are unchanged. Scope: only pytest-style `FAILED path::test` lines are read. jest `FAIL path`, `pytest -v` `path::t FAILED`, paths with spaces and Windows paths give no block. Measured on one real 242,380-character log (5 files, 90 failures): 7,304 to 7,547 characters, 4 of 5 files named to 5 of 5, full failing ids 18 of 90 before and after. It does not keep all ids, and it is not shown to help an agent finish tasks or lower total cost.
- Rerun delta in `hookbrake wrap`. When the same command is re-run in the same directory and session and a pytest-style run fails again, the output is compared with the previous run by test id plus a hash of its summary message. If the sets are identical and the output was compacted, the failure report is replaced by one line (count, up to 10 ids, raw-log pointer). Otherwise the normal compaction is kept and one line lists newly passing, new and changed-message failures. Wrapper only; the hook path is unchanged. State is a small JSON file under the HookBrake home. The `FAILED`/`ERROR` summary lines (ids up to the first " - ", so parametrized ids with spaces work) and the final counts line ("N failed, M passed") are compared, so deselected tests or an early stop read as changed. A test whose failure details change while its summary line stays the same still counts as unchanged; the raw log keeps the details. No token saving is claimed.
- When no raw log was saved (no artifacts directory) and failures were left out, the output now says they cannot be recovered from this output. Before it pointed to a raw log that did not exist.

### Changed
- The grouped-first-error-line note now says what is compared: the E line text with its padding and trailing whitespace stripped, otherwise exact. It used to say nothing was normalised.

### Fixed
- Documented the measured limit of the total output cap: it was stated as verified from a threshold of 1,000 up, but between 1,000 and 1,200 it was exceeded on test logs (up to about 150 characters with a long artifacts path in path mode, about 22 with a short path, 3 in handle mode; also on the earlier release). It is now stated as verified from 1,200 up. Not changed in code.
- Redaction of known provider tokens next to an underscore. Seventeen provider patterns (Anthropic, OpenAI, GitHub, AWS access key, PyPI, Stripe, Slack, SendGrid, Google API key and OAuth, npm, Docker, Vercel, Supabase, Hugging Face, Replicate, JWT) required a word boundary, which does not exist next to `_`, so a token in `tests/test_<token>.py` or `a_<token>_b` was printed. They now require only that the neighbour is not a letter or digit. Known limits: this covers only these known token shapes, not secret detection in general. A token glued to a letter or digit is still not matched. A pattern whose body allows `_` or `-` still pulls a glued suffix into the redaction. For `npm_`, `vcp_` and `sbp_` directly after an underscore, a token needs a digit in its first 20 characters, so most snake_case names are not redacted; as a result about 3% of random synthetic tokens of those three types with no digit there are still printed (synthetic rate, not a measured real-world rate). The `hf_` and `r8_` two-digit check looks ahead at most 64 characters on each side, so an `hf_` token whose first digit comes after 64 non-digit characters is not redacted. One local synthetic measurement, not a hardware-independent guarantee: repeated `hf_` over 150,000 characters took about 0.3 s on the test machine.

## 0.3.1 - 2026-11-29

### Changed
- Pytest output with one to three failing tests keeps each failing section whole when all of them fit the compaction budget (2 x `compact_threshold_chars`, minus footer), as long as no section has more E lines than the digest would keep (40). Before, the digest cut source context, captured output and nested pytest reports inside the failure and counted them as omitted. Reason: in the recorded pilot logs, later compactions of 5,000 to 9,500 character output with one failing test left cut lines inside that failure, and in 2 of 14 wrapped runs the agent then searched the raw log for text that the compacted output had dropped (crude check on the logs, not a finding). Development evidence only: on 4 real pytest outputs from one plain pilot run (other run, analogous to the wrapped ones, not their raw artifacts), three of four (4,576, 5,352 and 5,318 chars) now pass through unchanged instead of shrinking to 3,360 to 3,977 chars; the 9,491 char one still uses the digest. This gives up those savings on purpose. The 3-failure limit and the budget rule are candidate values, not validated, and no token saving is claimed. An independent check on 400 generated pytest outputs found every non-omission line of the old output still present in the new one and the size bound kept; in the 37 cases where output changed it was larger by a median of 2,514 characters. Whether that pays back in fewer agent turns is unproven.
- New opt-in `compact_min_input_chars` (default 0 = off): outputs up to that many characters pass through unchanged. Not enabled by default because the evidence for any default is only the same pilot logs it was derived from.

### Fixed
- A single long line shortened by the compactor can no longer come out longer than the original. On the no-marker clip path, input lines of 401 to 436 characters could be returned longer than received (for example 401 characters in, 435 out, including a "clipped 0 chars" note); the same band with a marker at the start was also affected. The clipped form is now used only when it actually shortens the line; otherwise the line is kept unchanged. Narrow correctness fix; it removes a small size overshoot on that band and no token saving is claimed. Output for lines the baseline already shortened is byte-identical. Regression tests: tests/test_clip_line_no_growth.py (length sweep 400 to 900 never grows across marker placements, differential goldens byte-identical, compact_output integration).

- `hookbrake compact` without `--threshold` ignored configuration and always used a hardcoded 4,000-character threshold. It now uses the configured `compact_threshold_chars` (global config, or repo config under the existing may-only-lower rule); an explicit `--threshold` still takes precedence. The default threshold itself is unchanged at 4,000, so out-of-the-box behavior is unchanged: this is a wiring bug fix, not a policy change, and no token saving is claimed. Regression tests: tests/test_compact_cli_threshold.py. Related coverage: tests/test_redactor_passthrough.py pins redaction on the passthrough path (the redact-before-compact ordering) for short output, for mid-size output under an opt-in `compact_min_input_chars` floor, and at the exact passthrough boundary.
- Saved raw output files are now written safely. Before, an unwritable or unusable artifacts directory made `hookbrake wrap` exit with an error and print none of the command's output; a symbolic link planted at the saved file's name was followed (changing the target's permissions, or creating a file at a link's target); and a leftover file with the same name was reused and presented as the full output. Now the text is written to a fresh temporary file and renamed over the final name, so a planted link or stale file is replaced and never written through, the content is always rewritten, and a failed save never raises: the command output is shown and the footer says "full output could not be saved" with no file path. Behavior change: an artifacts directory that is itself a symbolic link is refused, so a user who points `~/.hookbrake/artifacts` elsewhere with a link gets the output and that footer but no saved file. A process killed between the temporary file and the rename can leave a `.tmp-` file behind; nothing removes it. Covers redacted, newline-normalized text as HookBrake received it, not the original bytes. Tested on POSIX as a non-root user; not tested on Windows. Regression tests: tests/test_artifact_safety.py.
- Strict mode now redacts quoted key/value secrets (`{"api_key": "..."}`, dict reprs) and quoted values containing spaces, punctuation, escaped quotes or real line breaks (redacted whole when the closing quote is within 20,000 characters; before, only the first 8 or so characters of such a value could be redacted and the rest stayed visible), and unquoted values with trailing punctuation (redacted to the next delimiter). A quoted value whose closing quote is missing or farther than 20,000 characters is redacted to the end of the output (fail closed, may remove legitimate text). One level of escaped JSON inside a JSON string is covered. Settings such as `token_count` stay readable. Not covered: two or more levels of escaping, arrays, values under keys without a secret-like word, short values. Default mode is unchanged. Not complete secret detection.
- Firewall: deleting the remote `main` or `master` branch is denied (`git push origin :main`, `:refs/heads/master`, `--delete`, `-d`), under the existing force-push-primary rule. Other branches and tags are not affected. Git options placed before `push` (`git -C repo push --force origin main`) are no longer missed by the force-push rule. Accident prevention for common spellings, not a security boundary: a ref built at run time or a hosting API call is not detected.
- Known limits of the main/master push rules (documented, not changed): `--force-with-lease` and force refspecs such as `+HEAD:main` are allowed; text that merely mentions a denied push, and dry-run pushes, are denied. Redaction, strict mode: a raw apostrophe inside a single-quoted value that is not escaped (`'abc'def'`) ends the value there, so text after it is not redacted; escaped JSON inside a JSON string is covered to one level, including inner escaped quotes and backslashes.
- Failed-assertion context is no longer cut out of pytest failures. Each failing test keeps its failing source statement whole (a multi-line expected list is not split), the head and tail of its E lines, and the first and last 15 E lines of a nested pytest report (the actual result) with its `>` line. Up to 8 failures are detailed; with more, up to 4 representative ones (one per distinct first error line first, then distinct whole E blocks, then distinct statements). Total output (body, detail, footer and hint) is capped at the smaller of the raw log and twice `compact_threshold_chars`, verified from a threshold of 1,200 up (between 1,000 and 1,200 and below, the 200-character body floor plus footer and hint can exceed it). Limits: with 5 or more competing failures part of the nested actual output can still be cut (the output says so), and per-call output is larger than before. Found when a baseline run lost the expected lines of a multi-line assertion. Whether this changes agent results is not shown: see docs/real-task-demo.md for the null results.
- When many pytest-style failures do not fit the size budget, the compacted output now also lists the distinct first error lines (the first E line of each failure section, compared after stripping the padding after `E` and trailing whitespace, nothing else normalised, so opposite assertions and different quoted values stay separate; these are not proven root causes, and a message with an embedded id or path makes many groups), how many failing tests share each, and example test names, largest group first, using at most 45% of the body budget that remains after reserving the first 3 and last 8 lines, the two fixed notes and a fixed 90-character allowance (the detail block and the size cap in the entry above are separate); the failure id list gets the rest. It says how many first error lines are shown and how many failure sections they cover. The reported length is the whole output (body, detail, footer and hint); see the size cap in the entry above.
- When compaction cannot list every failure, the output now ends with a line giving the raw log path (quoted for the shell) and a `grep` command that lists the FAILED, ERROR and E lines (matching lines only, no surrounding context), and names the `compact_threshold_chars` setting. The size budget and what is kept are unchanged.
- Command checks are now linear-time on long input. Nine shell rules used a trigger word followed by a scan to the end of the line, which was quadratic (a 50,000-character command could take more than 12 seconds against a 5 second hook timeout). They are rewritten as bounded scans, checked against the original patterns by tests/test_linear_rules_equivalence.py and by timing tests at 20k and 200k characters. Decisions for the existing test corpus are unchanged. A package-internal `node_modules/**/.npmrc` path inside a single token longer than 512 characters is no longer exempted, so it is checked as a credential file. The 5000-character command limit is unchanged in this change.
- Identical-retry stop no longer disarmed by self-dirtying commands. Files that tools rewrite on every run (`__pycache__`, `*.pyc`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.coverage`, `*.egg-info` and similar) are left out of the worktree fingerprint, tracked or not. Any other edit or new file still resets the count. Found in a toy Codex run; offline repro only, not a general claim.
- The retry check now compares the fingerprint taken after each call with the one before the next (new `post_git_hash` column, migrated automatically), so a command's own logs and reports do not hide a loop. Changed files up to 1 MB are content-hashed, not only mtime and size. Outside a git repo a bounded file fingerprint is used (5000 files, 20 MB, about 1 second); when a cap is exceeded or git fails or times out the state is unknown and never counted as unchanged. Known limits: git-ignored changes are not seen, and a same-size edit that keeps the file's mtime may not be reported by git itself, so it can go unseen.
- The identical-retry limit is now outcome-aware. `hookbrake wrap` records a verified outcome (exit 0 is success, nonzero is failure); every other source, including native hook payloads, records "unknown" (an `is_error` flag of false is not treated as success). Two failed or unknown identical runs in an unchanged tree still block the third call. A verified success ends that run, so re-running a passing test or polling a service is no longer blocked at the 3rd call. Any identical streak is capped at 20 calls, or at `max_identical_retries` if that is higher. Outcomes are matched to the exact recorded call, so overlapping or concurrent identical commands do not receive each other's result. Native hook sessions keep the 3-call limit. New `outcome` column, migrated automatically.
- `max_identical_retries` above about 20 now takes effect. The recent-call window read for the check was fixed at 22 rows, so a higher setting could never block anything. The window now covers the configured limit.

### Added
- Documentation of a real-project run (python-attrs test suite): docs/real-task-demo.md and a README section.
- Read-only status commands treated as polls (`gh run/pr/issue view|list|checks|status`, `kubectl get|describe`, `docker ps|images|compose ps`) using a positive flag allowlist taken from the vendors' current references; `kubectl -o` only with wide, name, json or yaml. Same 20-call budget as read-only git.
- Global-config-only `readonly_poll_commands` (literal token prefixes). Ignored in repo config.

## 0.3.0 - 2026-11-28

Changes are limited to what is in this branch. Tested offline with the unit suite and a 100-case behaviour matrix; not run inside live Claude Code, Gemini CLI, Cursor or Codex CLI sessions.

### Added
- Advisory stdio MCP server (`check_command`, `redact_text`); see docs/MCP.md. It advises only and does not enforce.
- PreToolUse firewall denies `git commit` and `git tag` commands (including with `-C dir` or `-c k=v` before the subcommand) whose text contains a recognised credential format.
- Test scenarios derived from public Reddit and GitHub reports, labelled reported versus reproduced, with known gaps kept as expected failures.
- tests/behavior_matrix.py: 163 behaviour checks, run once per profile (default and `--strict`).

### Fixed
- Git global-option matching for the commit/tag secret check no longer backtracks exponentially (a ~100 character command of repeated `-C` options could stall the hook). Commands over 5000 characters are now denied with an explicit `command-too-long` reason instead of being scanned, because several line-scanning rules are quadratic; split the command or write large files with the editor tool.
- The `rm -rf` root/home/wildcard rule now also matches when the target is followed directly by a shell delimiter (`;`, `|`, `&`, `)`, `>`, `<`, backtick), for example `rm -rf /;ls`. Regex rule only: it is not a parser and does not cover every way to build a command.
- Python 3.10: the TOML fallback parser handles quoted keys, multi-line arrays, `#` inside strings and escapes, and gives clear errors for unsupported syntax.
- A repo-level config can only tighten guardrails, never relax them. Firewall no longer depends on the state store.
- An unreadable global config is now an explicit deny (hook) or error (CLI) instead of silently losing policy.
- Gemini hook timeout is written in milliseconds (5000); Claude stays in seconds. Gemini AfterTool output replacement and Cursor snake_case message fields follow the documented contracts (not run against live tools).
- Uninstall removes only hookbrake hook entries and keeps foreign hooks.
- State and artifact directories are created 0700 and files 0600 (new ones only).
- Secrets are redacted before `compact --save-artifacts`; DB-URL redaction is idempotent; force-push detection works through quotes.
- `rm -rf /*` and close variants (`-- /*`, `/*/`, `/.*`, `~/.*`, `${HOME}/*`) are now denied. Other system paths such as `/usr/*` are not covered.
- Loop breaker treats cosmetic differences (extra spaces, quote style) as the same command when the command has no `$`, backticks, globs or `~`; those are compared as written because quoting changes their meaning.

### Added (opt-in and default behaviour added after the first candidate)
- `strict_policy` (off by default; a repo config can only turn it on). When on it denies `git reset --hard`, `git clean -f/-d`, `git checkout -- .`, `git restore .`, `terraform|tofu|pulumi destroy`, `kubectl delete namespace`, SQL `DROP DATABASE|SCHEMA|TABLE` and bare `printenv`/`env`/`export -p`, and redacts generic `NAME=value` secrets (including quoted values with spaces), `mysql -pPASSWORD`, `sshpass -p` and `--password VALUE`.
- `hookbrake doctor`: read-only setup report; says "unknown" for sandbox or container state. docs/CONTAINMENT.md explains what a hook cannot cover. docs/LIVE_TEST.md is a checklist for running the adapters in a real tool; it has not been run.
- Default: `rm -rf` on top-level system directories (/usr, /bin, /etc, /var, /home, /opt and similar) is denied. Scoped paths such as /var/tmp/x stay allowed.
- Default: reads of `.npmrc` and `.kube/config` are denied like `.env`. `.npmrc.example` and similar names stay allowed.
- Default: repeated read-only git inspection (`git status`, `log`, `diff`, `show`, `rev-parse`, `ls-files`, `describe`, `remote -v`, `branch` listing, with optional `-C dir`) is allowed up to 19 repeats before the retry breaker trips. Any other command, or one with redirects, chaining or substitution, keeps the limit of 3.

### Output compaction (audited on realistic logs)
- The compactor kept failure evidence only for a few formats. An audit with 25 log shapes found it dropped the error from rustc (`error[E0308]`), npm (`ERR!`), Java stack traces, tsc, segmentation faults, `fatal:` lines and deprecation warnings, and dropped the final summary line and later failures when a run had over 100 failures. The failure marker set is wider, failure blocks are kept alternately from the start and the end, the first 3 and last 8 lines are reserved, and passing-test lines that carry a warning, error note or timing note are kept. Tests: tests/test_compactor_realistic.py.
- Compaction is lossy by design. Output with no recognisable failure or warning marker keeps only the start and end plus the raw-log pointer, so a detail in the middle of a long plain output is not shown to the agent. The hooks and `hookbrake wrap` save the full raw log to `~/.hookbrake/artifacts/`; `hookbrake compact` only does so with `--save-artifacts`.
- Character reduction on the benchmark logs is not a measure of agent accuracy or total token saving, and has not been measured on real agent sessions.
- Default: `node -e 'console.log(process.env.HOME)'` is no longer mistaken for a `.env` read.

### Compatibility note
- Gemini CLI: consumer Google login stopped working on 2026-06-18 per Google; the Gemini adapter is untested live and there is no Antigravity CLI adapter (see README).

### Compaction follow-ups (v17)
- Many failures: when per-failure context does not fit, failing test ids are listed back to back (shortened to the bare id if needed). 30, 40 and 100 distinct failing tests keep every id; 300 and 1000 list as many as fit from both ends and say how many remain only in the raw log.
- Measured limits at the 4,000-char default: every id kept up to about 90 short pytest ids or about 30 long ones; beyond that ids are shortened, then truncated with a count. Not all failures are always preserved.
- Huge lines keep windows around the first, middle and last failure marker (or start, middle and end when there is no marker).
- Large-input time: a substring prefilter brings 400k lines (13.9 MB) from 5.4 s back to about 1.1 s. A randomized test checks the prefilter never hides a regex match.
- Strict redaction no longer redacts names ending in NAME, PREFIX, SUFFIX, LABEL or REF (`client_secret_name`).
- The MongoDB URI test fixture is built from parts on a reserved `.invalid` host, because GitHub secret scanning flagged the earlier literal (synthetic, see the PR).

### Review follow-ups (v16)
- Default: copying or archiving credential files (`cp .npmrc /tmp/x`, `mv .env ...`, `rsync ~/.ssh/id_rsa ...`) is denied like reading them; a package's own `node_modules/**/.npmrc` is allowed; `chmod|chown -R` on `/`, `~` or a top-level system directory is denied.
- Strict: `aws s3 rm --recursive`, `aws s3 rb --force`, `docker system|volume prune` and `docker image prune -a` are denied. Redaction also covers `redis-cli -a`, `curl -u user:pass`, `docker login -p`, `aws configure set aws_secret_access_key`, `openssl -k` and `-pass pass:`; unquoted values need 8 or more characters; names that only contain a keyword inside a word (`tokenizer`) are not redacted. Not covered: unquoted passwords with spaces and `PASSWORD: some words` lines.
- Lockfile collapse matches the exact file name, so `docs/yarn.lock.md` is no longer collapsed. Lockfile sections over 12 lines are still replaced by a one-line summary.
- The 20th identical read-only git command in a row is blocked (19 are allowed), tested at the boundary.
- Not changed by design (documented): `git stash drop`, `git branch -D`, shell loops or other languages that build the environment dump.

### Behaviour to know
- Commands longer than 5000 characters are denied (`command-too-long`) while destructive-command or exfiltration blocking is on. This also blocks legitimate large heredocs; split them or use the editor tool. The cap is not configurable.
- The firewall and redactor are regex rules, not a shell parser or a sandbox.
- Strict mode is pattern-based. Handled: `git clean -n/--dry-run`, `git restore --staged`, `env | grep NAME` and `grep 'DROP TABLE' file` are allowed; names such as `TOKEN_COUNT=` or `API_KEY_FILE=` are not redacted; quoted passwords with spaces (`PASSWORD="a b c"`, `mysql -p'a b'`, `--password 'a b'`) are redacted. Environment dumps are also caught when written as `/usr/bin/env`, `command env`, `declare -x`, `compgen -e`, bare `set`, `cat /proc/self/environ`, and `python|node|ruby|perl` one-liners that print the whole environment (`os.environ`, `process.env`, `ENV.to_h`, `%ENV`); single-variable reads stay allowed. Still wrong in some cases: SQL `DROP` mentioned inside `echo`/`cat` is denied, other search tools are not recognised, unquoted passwords with spaces are not redacted, and environment dumps built other ways (shell loops, other languages) are not caught.
- Not validated in live Claude Code, Gemini CLI, Cursor or Codex CLI sessions.

### Upgrade notes
- Existing Gemini installs with a timeout of 5 should be reinstalled so it becomes 5000.
- Known gaps in the default profile by design: environment dumps, `git reset --hard`, `terraform destroy` and generic `NAME=value` secrets are allowed unless `strict_policy = true`.
