# What a release of HookBrake can show, and what it cannot

HB-18 of the trust-readiness audit, independent adoption and release evidence. The finding is that a reader
deciding whether to install this has no single place that says what was independently verified, at which
version, with which results, and what a reasonable reader should not conclude. This is that place, for 0.6.0.
It is written to be wrong in public if it overstates: every claim below names the file or the command that
backs it.

## What the independent audit found, and what happened to it

The audit was run against `29adb0e` (0.5.10) by someone outside the project. Its findings and their outcome
are in `docs/audit/trust-readiness-register.md`, one row per finding, with the commit that answered it and the
test that fails without the change. That register is the evidence; this document does not restate its rows.

Three of its verdicts, as written at 29adb0e, and what is true now:

| Audience, at 29adb0e | Verdict then | What has changed |
| --- | --- | --- |
| Linux/macOS developers using `hookbrake wrap` on noisy suites | conditional yes, after the P0 fixes | the P0 findings are fixed and pinned; the tool is still a productivity tool, not a sandbox |
| Windows developers, Antigravity CLI hook users | no, at 29adb0e | the Windows evasions (SEC-03), the launcher (WIN-01) and the false `agent-config-write` denial (UX-01) are fixed and pinned; the Windows figures are still not measured by this project |
| Security and compliance teams | no; use OS or container sandboxing | unchanged, and still correct: see "What is not established" |
| Teams reading `hookbrake stats` / `ledger` for ROI | do not trust the hook-path numbers | the double count is fixed (ACC-01) and the figures that were wrong are named in `docs/measured-results.md` |

## What can be checked in this repository, by command

- The full test suite. It is the only claim here that is re-established on every run: the corpus in
  `tests/attack_corpus/` (2,157 cases, 59 families) plus the rest of `tests/`.
- The firewall's measured coverage: `python tools/coverage_matrix.py`, whose output is
  `docs/audit/firewall-coverage-matrix.md`. At this head: 919 true positives, 2 false negatives (both the
  deliberate shell-wrapper cases the audit lists), 1,179 true negatives, 0 false positives.
- The cost of the firewall scan: `python tools/firewall_bench.py`, which the README quotes.
- Host-recorded savings, as opposed to HookBrake's own counters: `docs/measured-results.md` says which
  figures came from the host and which came from HookBrake's accounting, and ACC-01's row says what was wrong
  with the second kind.
- The wrapper's transparency: `docs/audit/wrapper-fidelity.md`, 18 differential cases with the two named
  differences.

## What is not established

Stated plainly, because a release note that leaves these out is the kind of evidence the audit objected to.

- **No host has been shown to enforce a decision, on this machine, in this pass.** The live half of HB-01 is a
  contract with tests, not an observation: no host command line was available to run. Every claim about what a
  host does with the hook is a claim about the contract the adapter implements.
- **Windows is not measured by this project.** The Windows-specific code paths are pinned by tests that run
  everywhere, and the Windows failures the audit reported are fixed, but no Windows machine is in this
  project's loop, and the README's Windows statements say what they are based on.
- **Hook latency end to end is not claimed.** The README gives the in-process scan cost, measured by
  `tools/firewall_bench.py`, and says so; the audit measured about 350-430 ms per tool call on its Windows
  machine, which is dominated by interpreter start and is not a number this project can verify.
- **The compaction savings figures are estimates from HookBrake's own counters** except where
  `docs/measured-results.md` says they came from a host. The estimator's own interval is documented in
  `src/hookbrake/tokens.py` as a heuristic, not a bound.
- **A release is a set of commits and a version number.** The version this document describes is the one in
  `src/hookbrake/__init__.py`, and `tests/test_release_evidence.py` fails if the tracked install artifacts
  disagree with it.

## What was stale in the repository itself

Found while writing this, and fixed in the same commit: the tracked Agent Plugins install artifacts under
`.agents/plugins/hookbrake/` said `0.5.3` in `plugin.json`, and their `hooks.json` still named an absolute
interpreter path with an inline `sys.path` fix from an older installer generation. What the installer writes
today is `./hookbrake-hook` with the wrapper beside it. Both files are now regenerated from the installer's own
functions, and a test compares them to those functions so they cannot drift again.

One thing that comparison has to say out loud: the tracked `hooks.json` is the **POSIX form**. Install writes the
launcher name the platform uses, and on Windows that is `hookbrake-hook.cmd`, so a single tracked file cannot equal
what install writes on every platform. The test therefore compares the tracked file to the POSIX rendering of
`installer._plugin_hooks()` on all platforms, and separately asserts on Windows that `_launcher_name()` is the
`.cmd` form, so the platform difference is pinned rather than skipped.

`.agents/hooks.json` is install output for the maintainer's machine and names that machine's interpreter on
purpose; it is not evidence about a user's install, and nothing in this document relies on it.
