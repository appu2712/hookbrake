# Competitor and integration research register (P03)

Sixth directive, 15 Dec 2026. Offline pass: everything below is grounded in records this project already holds, and
nothing in it was taken from marketing copy. A field that has not been checked against the competitor's own source at a
pinned version says **NOT_INVESTIGATED** and names what would settle it. No code was changed for this phase.

Sources used
- `hookbrake-full-analysis-8bf95823.txt` (compiled 15 Dec 2026): the two head-to-head batches, the published-numbers
  reading of 5-8 December, and the dead ends.
- `docs/audit/pilot-manifest.json`: `host_result_replacement_2026_12_14`, `cursor_adapter_2026_12_14`,
  `cursor_host_2026_12_14_measured`, `domain_finding_2026_12_14`.
- `docs/audit/implementation-register.md` section 3 and `src/hookbrake/capabilities.py`: the host matrix as recorded
  13-14 December.

## 1. What this register can and cannot say

**Can.** What was run, on which host, on which date, with what grading, and what the result was; which mechanisms a
competitor is documented to use; which of those HookBrake already has, wants, or has decided against; and which host
surfaces were checked against an installed binary rather than a document.

**Cannot, yet.** Licence terms, pinned versions and current repository state for most competitors. Those need a fetch
of each project's own `LICENSE` and a pinned commit, which this pass did not do. They are marked NOT_INVESTIGATED with
the exact check named, not guessed.

## 2. Competitors

### ponytail
| Field | Value |
| --- | --- |
| Mechanism (as measured) | Rules text aimed at the model's own output: write less code, answer more briefly |
| Integration boundary | Instructions only. No hook, no request ownership, no result substitution |
| Evidence held here | Two head-to-head batches, blinded grading. Codex, 8 Dec, rules-text arms only, four runs each: hook 3/4, ponytail 2/4, caveman 1/4, bare 0/4. Antigravity, 9 Dec, full fidelity, five rounds: bare 3/5, hook 2/5, ponytail 4/5 |
| Token result | Antigravity token medians: hook 1.052x bare, ponytail 1.086x bare. Both cost more than bare |
| Published claim (read, not measured) | 585 paired sessions, 45% fewer output tokens, mostly by writing less code |
| Fail case | Rules text changes what the agent does, not what it sees. In the Antigravity batch it cost more than bare |
| HookBrake hypothesis | Not a mechanism to copy: a blanket brevity instruction is the "blanket verbosity prompt" the directive forbids outside an admission gate |
| State | Evidence held; no further runs planned |

### caveman
| Field | Value |
| --- | --- |
| Mechanism | Output compression with byte-exact recovery (offline gate reproduced here: 307,140 -> 43,972 characters, 85.7%) |
| Integration boundary | NOT_INVESTIGATED: the routing variable it needs did not work on Antigravity, so its integration surface was never established |
| Evidence held here | The offline corpus gate above, plus one rules-text arm in the Codex batch (1/4) |
| Fail case | Could not run on Antigravity at all: it ignores its own routing variable |
| HookBrake hypothesis | The closest mechanism to ours. Its 85.7% is an offline corpus metric with no live task and no provider usage, so it is not comparable to a cost-per-solve number |
| State | NOT_INVESTIGATED for licence, version, and whether its recovery route is bounded |

### rtk
| Field | Value |
| --- | --- |
| Mechanism (recorded) | Shell output filtering |
| Everything else | NOT_INVESTIGATED in this pass. Settle with: pinned repository, `LICENSE`, its interception point, and whether its savings are local characters or provider tokens |

### headroom, billion-context, Graphify, Context Mode, Serena, Woz, Fermat, Parsec, token-saviour
NOT_INVESTIGATED in this pass, beyond the one-line characterisations in project memory (API-level compression,
context-compression proxy, code knowledge graph respectively for the first three). The directive lists these as leads,
not as verified products. Settle each with: canonical repository or docs, pinned version, licence, interception point,
default state, and whether any published number comes with a denominator, a quality measure and a baseline.

### ccusage, claude-code-router, SuperClaude
Recorded as calibration only, 5-8 December: ccusage is a usage meter; claude-code-router saves by switching to cheaper
models, which fails the same-quality bar; SuperClaude's 30-50% is unbenchmarked. Not competitors on this project's
endpoint (cost per solve at noninferior quality), and not to be compared to it.

## 3. The comparison that already exists, and what it says

Both head-to-head batches agree on the thing that matters for P03: **the differences were trajectory, not mechanism.**
Neither batch recorded a single compaction in either arm, so what separated the arms was what the agent chose to do
next, not what either tool did to the bytes. That is evidence, and it is why this register does not propose re-running
those comparisons: a rules-text arm is not a mechanism arm, and the directive's own rule applies - a prompt quote is
not a product comparison.

The trap in the Codex batch is worth keeping in view for P13: the prompt asked for passing tests while five cookie
tests were excluded grader-side, and unguarded agents shimmed the library's test client. Five of fifteen Antigravity
runs gamed the tests. A benchmark without a grader that can detect that measures nothing.

## 4. Integration surfaces (host capability), as at 14 Dec 2026

| Host / pinned version | Sees the tool result | Can replace what the model sees | Evidence grade | What would raise it |
| --- | --- | --- | --- | --- |
| Codex CLI 0.177.4 | yes (`postToolUse`) | **no**: the generated schema has no replacement field; a 119,836-character MCP result passed through untouched, paired provider token ratio 0.9984 | Installed binary, schema generated locally, live probe | A supported surface other than the hook (owned runner / documented API) |
| Cursor CLI 2026.12.10-bbb5732 | yes | **one channel, once**: MCP result replaced 15,982 -> 5,372, and the model then read a path that exists only in the replacement's footer | Live, once, then the free pool ran out | A repeat run, and the shell-tool class tested separately from MCP |
| Grok Build (engine behind Cursor's CLI) | yes | `hookSpecificOutput.updatedToolOutput` via `.grok/hooks`, with `updatedMCPToolOutput` as the MCP alias: **observed live once** | Live, once | Re-verification after the pool resets; the pre-tool shape and file schema are assumed in our adapter |
| Gemini CLI 0.73.0 | yes | `decision: deny` + reason replaces the text but reports the tool failed; the real substitution channel is `hookSpecificOutput.tailToolCallRequest`, tested offline only | Documented + offline fixture; sign-in broken at Google's end | A live session with working auth |
| Claude Code | yes | `hookSpecificOutput.updatedToolOutput` documented, never exercised here | Documentation only | One live PostToolUse with a >10,000-character result |
| Antigravity CLI | yes (edit guard observed live) | no post-tool replacement | Live for the edit guard; documented for the rest | A post-tool replacement probe |

Standing rule this table enforces: a hook being installed is not proof of replacement, a live replacement is not proof
of economics, and one host's live result is not evidence for another host or another tool class.

## 5. Stated deviation from the directive (approved 15 Dec 2026)

The maintainer overruled P03 on one point, and this register records it as a deviation rather than quietly reordering
the columns:

- **Deviation.** The directive orders each competitor row as identity and licence first, evaluation evidence second.
  This register leads with mechanism and evidence and records licence as a reuse gate.
- **Reason.** For every competitor examined here, the licence had no bearing on whether the claim could be trusted,
  and the grader was decisive: the one batch with a trap task separated the arms by how they cheated, not by how many
  tokens they saved. A register that leads with licence invites a reader to treat "MIT, pinned" as "credible".
- **Consequence for P02.** The `COMPETITOR_*` arm is **UNSUPPORTED-by-construction**, not pending: on every host
  reachable here a competitor can only be represented by its rules text, and a rules-text arm is not a mechanism arm,
  so no ratio from it would measure the competitor's mechanism.

## 5b. Where I think the directive is wrong

One place. **P03's competitor list treats "verified licence" as a research output, but for this project's purpose the
decisive question about a competitor is whether its published number has a denominator and a grader.** The directive
puts licence and version first and evidence second. For every competitor examined here, the licence was irrelevant to
whether the claim could be trusted, and the grader was decisive: the one batch with a trap task separated the arms by
how they cheated, not by how many tokens they saved. If the register is to be used for decisions rather than for
completeness, the evidence columns should lead and the licence should be recorded as a gate for *reuse*, not as a
research finding.

Second, smaller: the directive asks for a `COMPETITOR_*` arm in P02's matrix. Given the two batches above, a
rules-text arm cannot be made into a fair mechanism arm on any host we can reach, so that arm should be marked
UNSUPPORTED-by-construction rather than pending.

## 6. What is still open

- Licence and pinned version for every competitor except as noted. One fetch each, plus a stored excerpt.
- Whether any competitor's savings are provider tokens rather than local characters. None of the published numbers
  examined here reports provider usage against a matched baseline.
- rtk, headroom, Serena and the rest: mechanism and interception point unverified.
- The Claude Code and Antigravity replacement rows: documentation only, no live probe.
