# HookBrake: integration record for the third source-code directive

Branch `review/audit-phase-a`. Integration commit `fc66152`; reproduction and structure evidence `b861869`.
Full suite on a clean clone of `b861869`: **1236 passed, 2 skipped, 5357 subtests**, Python 3.10.12.

This document is written against the directive's own sections so each can be checked off. Every claim names the
commit or the test that supports it.

---

## 1. What was integrated, sections 1 to 4

### Section 1 — lexical, lossless JSON compression (`src/hookbrake/shapes.py`)

**Already present and kept.** `_no_duplicate_keys` and `_no_nonfinite` validation; the refusal of malformed input;
the profitability gate itself.

**Newly integrated.** Parsing is now validation only. The output is built from the original characters by a
two-state scanner (`in_string`, `escaped`) that drops whitespace outside strings and leaves everything inside a string
untouched. `_finite_lexeme` keeps the numeric lexeme exactly as written while still rejecting magnitudes outside the
finite float range, with `OverflowError` handled; `parse_float`/`parse_int` are wired so no number is ever
reconstructed from a Python float.

**Tests** (`tests/test_architecture_followup.py`): `test_every_numeric_lexeme_and_escape_survives`,
`test_whitespace_inside_a_string_is_untouched`, `test_malformed_and_duplicate_and_nonfinite_are_refused`,
`test_a_small_document_is_left_alone`.

### Section 2 — mathematical validation in the controller (`src/hookbrake/netbenefit.py`)

**Already present and kept.** The unknown-versus-zero discipline, the conservative bound comparison, the
recovery-cost upper bound, the per-term rejection messages.

**Newly integrated.** `math.isfinite` guards on the recovery fields, the safety margin and the three overhead terms
(`extra_model_calls`, `extra_tool_calls`, `polling`). Non-finite values are reported as non-finite rather than as
negative. Integers too large for a float are rejected instead of raising `OverflowError`. The derived margin is
checked too, because finite inputs can still overflow. A shared `_finite()` helper backs the checks.

**Tests.** Eight parametrised cases for the safety margin (`nan`, `±inf`, `-1`, `True`, `False`, `"100"`, `None`),
fifteen for the overhead terms, three for recovery values, one for a 10**400 integer, one asserting that
`float("nan") < 0` is `False` so the comparison alone cannot be trusted, and positive controls
(`test_a_valid_safety_margin_still_admits_a_profitable_candidate`) so the suite cannot pass by rejecting everything.

### Section 3 — artificial trailing newline (`src/hookbrake/wrapper.py`)

**Already present and removed.** The `combined + "\n"` emission and the `_emit_extra` compensation in the accounting.

**Newly integrated.** `sys.stdout.write(combined)` and `chars_saved = decision_record["net_chars"]`. The emitted
payload is now the evaluated payload. Covered by
`test_the_buffered_path_emits_the_payload_without_adding_a_newline`.

### Section 4 — regression module

`tests/test_architecture_followup.py`, **34 tests**, covering the lexical preservation cases, the refusal cases, the
per-field non-finite and negative rejections, the oversized-integer case, the positive controls, and the buffered-path
emission. Full suite at `fc66152`: **1236 passed, 2 skipped, 5357 subtests**.

---

## 2. The one deviation from the directive, with the demonstration

The reference implementation decides profitability with `estimate_tokens(out) < estimate_tokens(text)`. This
branch's `estimate_tokens` is `max(chars/4, token runs)`. JSON is punctuation-dense, so the token-run count dominates
and a whitespace-only rewrite scores as exactly the same size.

Observed on a 770-character document of eight objects containing `1.5000`, a 29-digit decimal, `1e-7`, `-0` and a
`\u0041` escape:

```
chars: original 770   lexically compacted 689
estimate original 337   estimate compacted 337
literal gate estimate_tokens(out) < estimate_tokens(text): False
token runs identical: True
implemented compact_json returns a document: True  (689 chars)
```

So the literal gate returns `None` for every real JSON document on this branch, which would silently disable the
shape the directive is fixing.

**What was implemented instead.** When the two token-run sequences are provably identical — which whitespace removal
guarantees, and which the code checks rather than assumes — the character comparison decides, with a **32-character
minimum** so a trivial saving leaves the original bytes alone. Any rewrite that is not whitespace-identical still has
to clear the full token estimate. The directive's own warning ("do not assume that removing characters necessarily
removes provider tokens") is the reason the token gate is still the first test; the character comparison only applies
where the token evidence cannot distinguish the two documents.

If the literal behaviour is preferred, the change is two lines and the demonstration above is what it produces.

---

## 3. Section 7 step 5 — reproduction against the pre-fix revision

Pre-fix revision `5dbdd16`; fixed revision `b861869`. Reproduced with `tools/reproduce_directive_defects.py`, which
takes a source tree and reports all three defects, run against a worktree of each revision.

| defect | behaviour at `5dbdd16` (pre-fix) | behaviour at `b861869` (fixed) | how observed |
| --- | --- | --- | --- |
| number and string lexemes rewritten | `1.5000` → `1.5`, `1e-7` → `1e-07`, `-0` → `0`, the 29-digit decimal truncated to `0.12345678901234568`, `"\u0041"` → `"A"` | all preserved byte for byte | `compact_json` on the same 770-character document at each revision |
| NaN recovery value accepted | `Recovery(0.1, nan, 0, 0).bound()` returned `nan` with an empty reason | returns `None, "retrieval_tokens is nonfinite"` | calling `bound()` directly at each revision |
| **NaN safety margin admitted a candidate** | `decide(original_tokens=40000, optimized_tokens=8000, safety_margin_tokens=nan, ...)` returned `admitted: True` with the reason *"benefit >= 16000 tokens clears cost <= nan tokens by nan"* | returns `admitted: False`, reason `"invalid safety margin (nan)"` | an otherwise-admissible candidate: zero-cost recovery, every other term known, so the margin is the only thing that can reject |
| artificial trailing newline | a command printing `abc` with no newline emitted `'abc\n'` | emits `'abc'` | `run_wrapped_command` on `print('abc', end='')` at each revision |

The third row is the serious one. The pre-fix controller did not merely tolerate a NaN: it **admitted** the
optimization and printed `nan` on both sides of its own comparison. That controller decides what gets compacted in
production. The fixture passes a zero-cost `Recovery` and known values for every other term specifically so the
rejection cannot be attributed to an unrelated condition, which is what the directive asks for.

The defect is also documented in the pre-fix source itself: the shipped docstring read *"Number lexemes are
re-serialised, so 1.50 becomes 1.5; the value is unchanged."* The behaviour was written down as acceptable by the code
that had it.

---

## 4. The goldens that moved

| file / test | byte change | reason |
| --- | --- | --- |
| `tests/fixtures/golden_wrap_stdout_pathmode.txt` | lost its single final newline (ends `]` instead of `]\n`) | the buffered path no longer appends a newline after candidate selection |
| `tests/fixtures/golden_wrap_stdout_handlemode.txt` | same single-byte change | same |
| `test_trailing_newline_normalized` → `test_no_artificial_trailing_newline` | asserted `"abc\n"` in output; now asserts `out == "abc"` | the previous assertion was the wrapper's own formatting leaking into model-visible output |
| `test_wrap_recovery::test_byte_exact_recovery_except_redacted` | pointer regex `[\r\n]` → `(?:[\r\n]|$)` | the recovery pointer may now end the stream, since nothing follows it |

Each carries the reason in the test body. The expected bytes were changed **with** the code, not re-pinned to
whatever the code happened to print: the newline's removal is the change under test, and the golden states the bytes
that removal should produce.

---

## 5. Section 5 — what is covered, and what is not

**Covered by the 34 tests.** Lexical preservation across the directive's JSON list (trailing zeros, arbitrary
precision decimals, scientific notation, negative zero, unicode escapes, whitespace inside strings, already-minified
and large documents); refusal of malformed input, duplicate keys, NaN/Infinity and overflowing exponents; token
unprofitability leaving the document alone; non-finite and negative rejection in every numeric controller field;
oversized integers; the positive controls the directive requires.

**Not covered, and not settled.**

- Subprocess byte comparisons of native versus wrapped **stdout bytes, stderr bytes and exit status**, across
  buffered and streaming paths, with and without trailing newlines, empty output, multiple trailing newlines, a
  successful command writing warnings to stderr, and a failed command with valid stdout. This is the next piece of
  work and it is the only way to establish the pass-through claim rather than assert it.
- The rule **"no optional formatting, metadata, prefetch or recovery instructions may be appended after baseline
  selection"** is not yet satisfied. Today the recovery pointer and the injection warning are both appended after
  selection. Removing the pointer would remove the only route back to the original bytes, so this needs a decision
  rather than a patch: either the pointer becomes part of the candidate that is evaluated (and therefore charged
  against the saving), or the rule is scoped to non-security, non-recovery additions. It is recorded as open.

---

## 6. Section 6 — repository structure

Neither file was ever lost from this branch.

```
$ git log --diff-filter=D -- .gitignore .gitattributes
(no output)
$ git log --oneline -1 -- .gitignore
9b4f190 feat: initial hookbrake v0.1.0 runtime circuit-breaker, secret vault, compactor, and auditor
$ git log --oneline -1 -- .gitattributes
cbc1a9c Configure .gitattributes for fixture files
```

Both files are present at `b861869`, and no commit in the branch's history deletes either. The omission described in
the directive occurred in the repackaged ZIP only, so there was nothing to restore.

---

## 7. Section 8 — our evidence versus the independent implementation's

The independent implementation reported **20 targeted tests passing**, one initial failure on the existing overflow
refusal (policy retained, then passing), a **complete regression suite that timed out and was never verified**, and
that **nothing was pushed, merged or published**.

Our evidence at `b861869`, on a clean clone: **1236 passed, 2 skipped, 5357 subtests**, and the three defects
reproduced at the pre-fix revision and shown fixed at the integration commit (§3).

What that establishes: the patch passes the whole existing suite in this environment, and the three defects were real
and are gone.

What it does not establish: that the suite is green on Windows or macOS (CI for those was not run as part of this
work), that the wrapper is byte-identical end to end (§5), or that any of it reduces provider tokens (§9).

---

## 8. Section 9 — triage of the remaining architecture programme

**Done, verifiable in the tree.** Centralised final candidate construction (every optional addition is built before
the decision; `_choose_payload`); complete model-visible payload accounting (five numbers, signed net, measured on the
emitted bytes); deterministic verification of emission (the streaming and hold invariant tests); a conservative
net-benefit controller with unknown-is-rejection (built and tested, **in shadow**); model-specific estimation with a
corrected CJK factor; provider usage collection (parsers, cumulative ledger that counts a re-read once,
reconciliation with a NOT COMPARABLE outcome, and a Codex run kit); mandatory-information preservation for JSON and
the shape engines; selective artifact retrieval in the limited form that exists today (pointer plus the
`retrieve`/`artifact` commands).

**Blocked, with what each waits on.**

- Live provider-usage verification and the first reconciliation number: waits on one real Codex session. The kit is
  built and unrun; the user's Codex usage limit is exhausted until it resets.
- Exact tokenizers: waits on a decision about dependencies. The standard library has none, so the estimate stays a
  documented heuristic interval, and the register says so rather than presenting it as a bound.
- The controller leaving shadow mode: waits on the same two, because its unbounded terms (`extra_model_calls`,
  `extra_tool_calls`, `polling`, `host_capability`) need session data before they can be measured rather than assumed.

**Not started, in the order I would take them.**

1. Section 5's subprocess byte-comparison suite, which also settles the "nothing appended after selection" question.
2. The remaining Phase A findings: C3 registry resolution widening (pip.conf, `.npmrc`, scoped registries, precedence)
   and C7-C11, C16, C18, C19, C20.
3. Semantic diagnostics beyond the rerun-delta fingerprint.
4. Lossless template factoring.
5. Repository indexing and symbol-aware retrieval.
6. Execution-efficiency work and supported context management.
7. Live end-to-end task-quality arms of the harness (the task set and scoring exist; the live arm is the same quota
   blocker).

---

## 9. What is not verified

- **No live host run.** Nothing in this work has been exercised against a running Claude Code, Codex or Gemini
  session. Every host contract in the capability matrix is at `documented` evidence, and `live_verified()` returns an
  empty tuple by design.
- **No provider token number.** Every token figure in the tests and the harness is a local estimate from characters.
  Nothing here establishes a provider-token saving, and no document in this work should be read as claiming one.
- **The reconciliation has not been run.** The collector, the ledger, the per-field reconciliation and the Codex kit
  exist and are tested against fixtures; the first run against a real session is blocked on the user's Codex quota
  reset. Until it runs, "our numbers match the provider's" is untested.
- **Exact tokenization is unavailable.** Under the no-mandatory-dependency rule there is no provider tokenizer, so
  every interval is heuristic, the CJK factor is a bracket rather than a measurement, and the register says so.
- **The controller is still in shadow.** The fitted cost-ratio curve remains the live gate. The controller's verdict
  is recorded next to the live verdict on every decision, and the definition of done for flipping it (bounds from
  named sources, a 200-decision divergence window, zero permissive disagreements, and a single commit that changes the
  authority line) is recorded in the unresolved-risk register. It has not been met.
