# Unresolved-risk register

What is still open, and what would close it. Statuses follow the implementation register: `REPRODUCED`,
`PARTIALLY_FIXED`, `CONTAINED`, `BLOCKED`, `NOT_YET_INVESTIGATED`.

## Open findings (13 REPRODUCED, not yet fixed)

| Finding | Risk | Phase |
| --- | --- | --- |
| B3 rerun-delta | identical `FAILED id - message` is treated as identical output, so changed assertion values are collapsed | Phase C |
| B4 adapters | stderr merged into the text, error inferred from stderr presence, no exit status or tri-state outcome | Phase C |
| B5 adapters | session id falls back to the literal `default`, so state collides across workspaces | Phase C |
| C7 injection scan | 200,000-character cap, and a clean scan proves nothing | Phase C |
| C8 secret scan | same cap, warn-only after exposure | Phase C |
| C9 rate limit | bare `429` and `rate limit` in source text raise the warning | Phase C |
| C10 latency log | trim is read-modify-write without a lock, so concurrent lines are lost | Phase C |
| C11 style note | the note can arrive twice (hook path plus `style-note`) | Phase C |
| C16 extended firewall | lexical rules flag quoted text | Phase C |
| C18 editguard | a legitimate test addition raises the tampering notice | Phase C |
| C19 MCP payload | every result carries the payload twice (content and structuredContent) | Phase D |
| D1 retrieve | unbounded recovery path beside the bounded `artifact` command | Phase D |

## Contained, not solved

- **C15 tables**: table row-elision is disabled, which is containment. A lossless structured-data view is Phase C
  work. JSON is now whitespace-only, which is lossless but rarely earns its place.
- **C12-C14**: fixed by removing the lossy transform, not by making it safe. Any future structured-data optimizer
  must preserve exact numeric literals, exponents, escapes, Unicode, array order and key order.

## Known limits inside fixed findings

- **A5**: the CJK point estimate runs low (500 for ~2,000-3,000 real tokens). The interval catches it only across
  classes. No exact tokenizer path is implemented.
- **A7**: identity is the canonical path, so a moved workspace becomes a new project. A repo-identity (remote URL)
  would be better.
- **A4**: the README and config help use the new key; old notes and blog posts still use the old name.
- **C3**: registry identity is resolved from the command line only. Inherited env vars beyond the two recognised
  ones, `pip.conf`, `.npmrc`, scoped registries, workspace configuration and registry precedence are **not** yet
  handled; an unknown registry should mean no network, and that is not fully true yet.
- **C4**: `--trust-config` is per invocation, so a user who types it reflexively re-opens the risk.
- **C20 (new, OBSERVED_STATIC)**: the Cursor hooks documentation fetched 13 Dec 2026
  (https://cursor.com/docs/hooks) documents `permission`, `user_message`, `agent_message`, `continue` and
  `failClosed`, and does not document `modified_output`, which the Cursor adapter emits to replace a tool result.
  Either the field works undocumented or Cursor compaction is a no-op. Needs a live check.

## BLOCKED

- **F1 live host verification** (all five hosts, every `L` cell of the host matrix). Steps to unblock: on a
  disposable home, `hookbrake install --<host>`, run one benign tool call whose output exceeds 10,000 characters,
  and record what the model sees (and, for Gemini, that the deny-as-replacement path does not report the tool as
  failed). Requires a host binary and a signed-in account; neither exists in this environment and installing one
  spends the maintainer's plan quota.

## NOT_YET_INVESTIGATED (reopened after maintainer correction)

`usage`, `history`, `progress_channel`, `dynamic_tools`, `poll_control`. The surfaces looked at so far are in the
implementation register's matrix, with URLs. `usage` is the one that matters next: Claude status line, `codex exec
--json` and Gemini `--output-format json` all report token usage, and `usage.py` can already hold it.

## Verification gaps

- **The editguard flake.** `tests/test_editguard.py::test_full_mode_rewrites_bash_and_guards_patch` failed once in a
  full-suite run on 13 Dec and passed in 15 consecutive isolated runs and 3 full runs after. Cause not found. It
  launches a subprocess with `env = dict(os.environ, ...)`, so inherited environment is the first thing to check;
  the next failure will carry stdout/stderr in the assertion message once that instrumentation is added.
- **Property-based, adversarial, concurrency and cross-platform tests** are not yet written for the wrapper
  candidate pipeline, the adapters or the state store.
- **No end-to-end task-quality harness.** Session-level savings cannot be claimed without one.

## B1 (PARTIALLY_FIXED)

The buffered path now meets the review's requirement: complete candidates built before the decision, five numbers
recorded separately, signed net measured on the emitted bytes, rejected candidates recorded with their negative
net, and a class-aware admission bound with the guardrail (narrow comparison only when the whole payload stays in
the baseline's content class). **Open:** the streaming path has the same logic but no passing acceptance test. With
the cutoff pinned low the addition is still admitted inside the tail's own saving, so the fixture has to make the
tail's saving smaller than the addition before the test can tell the two behaviours apart. Until that test exists
the streaming path is untested, which for the wrapper is the half most likely to be silently wrong.
