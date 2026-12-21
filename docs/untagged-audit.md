# What is in the branch that is not in 0.5.4

**Published.** 0.5.5 is tagged `v0.5.5` (annotated) and released on GitHub at commit `a0dab60`, which carries the same
`src/` and the same corpus as `4656745`, the commit whose wheel was measured for the readback. The PyPI upload is
triggered by the release event and has not run: the repository's Actions queue has been stalled since 21 December
12:27Z, so `Publish to PyPI` for this commit sits queued. Until it completes, 0.5.5 is on GitHub and not on PyPI.


For the tag decision: the shape of the change, the new modules, and anything sitting in the tree that is not wired.

## Size

140 files, 21718 insertions, 844 deletions since `v0.5.4`.

| area | change |
| --- | --- |
| `src/hookbrake/syntax/` | new package: lexer, POSIX/cmd/PowerShell parsers, resolver, verb table, decoder, rule layer (3086 lines in `rules.py` alone) |
| `src/hookbrake/staged.py` | new: the session-state guards - staged files, moves, secret reads, scripts written and run, dangerous content, package extracts |
| `src/hookbrake/firewall.py` | reworked to ask the parser first and keep the regex net behind it |
| `src/hookbrake/cli.py` | +393: the staged-chain block, the fail-closed payload path, the wire contract per harness |
| `src/hookbrake/state.py` | +172: `staged_files`, `record_staged_files`, `rule_error` metric, lock-error recognition |
| `tests/` | the merged 2117-case corpus, the runner, the Windows semantics suite, the smoke test over rule evaluation |
| `docs/` | `audit/DEFECTS.md` §17 and the three failure classes, `corpus-table.md`, `features.md`, `ci-concurrency.patch` |

## Anything half-built or unwired

Checked mechanically: every public function in the new modules has a caller outside its own file, except
`expand_tilde` and `known_variables`, which are used inside `resolve.py` and `rules.py` respectively - not dead, just
module-local. No config key is defined without a reader (`global_flat` is read inside `config.py`, where it is built).

One thing is deliberately not wired, and it is stated here rather than left to be discovered: `tests/test_windows_leg.py`
carries the end-to-end Windows steps, skipped on POSIX, and it has not yet run on `windows-latest` because the Actions
queue is stalled.

**Platforms, for this build.** Everything measured for 0.5.5 ran on Ubuntu 22.04.5 LTS with Python 3.10.12: the corpus,
the full suite, and the wheel readback. macOS and Windows have not been run against this build; their path rules are
covered by the path-model tests, and nothing else on those platforms is verified for 0.5.5.

A CI concurrency group was prepared and is not in the tree: the push token cannot carry a workflow change, and a
workflow commit in the branch would block every later push. The four lines are in the release handover instead.

## Rules that changed behaviour since 0.5.4

Named because each one is a decision a user could notice, and each has a corpus case:

- A named-path discard (`git restore <path>`, `git checkout -- <path>`) warns; the whole worktree still denies.
- A cloud or database destroy denies by default rather than only under `strict_policy`.
- A recursive delete of a direct child of the home root warns unless the name is a known throwaway; a recursive
  ownership change inside a home tree warns.
- A file copied out of a package into the working tree warns; so does a script this session wrote and then runs, a
  script whose content was flagged and is then made executable, and install scripts switched on before an install.
- `find` with no name or path predicate that deletes its own matches denies.
- MCP tool arguments are judged: a workflow file, a credential named in text, a home path moved, a forced push as a
  boolean, a credential file read.
