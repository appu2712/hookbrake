# Duplicated logic where one copy can be fixed and the other not

Written 18 December 2026 after cohort 6, at the point where two verifiers disagreed about the same payload. The question
is not "is there duplicated code" but "is there a second copy of a rule, where fixing one copy leaves the other live".

## 1. Preservation gates: three checks, two rules - live duplicate, proven to disagree

| Module | Question it asks | How |
| --- | --- | --- |
| `coverage.py` | does the render still carry the facts the original's own text carries? | reads shapes from the original's text: build diagnostics, traceback frames, paren diagnostics, diffs, assertion values, Jest pairs, cargo panics, FAILED identities |
| `completeness.py` | does the payload still contain every diagnostic the raw text carries? | its own inventory of shapes: JVM frames, make, msbuild, ruby, kotlin, merge conflicts, tsc paren, compiler locations, tracebacks, test failures |
| `invariants.py` (`diagnostic-facts`) | are the parsed facts the same multiset? | re-parses both sides through the parser registry |

Three modules, one question, three shape lists. **Proved to disagree** (probe run today, payload `[hookbrake diagnostics]
1 event` against each original):

| Original | `coverage` | `completeness` |
| --- | --- | --- |
| `Expected: 42 / Received: 41 / FAILED tests/x.py::t` | refuses | incomplete |
| cargo `panicked at src/w.rs:42:5:` with `left`/`right` | refuses | **complete** |
| diff hunk `@@ -1,3 +1,3 @@` | refuses | **complete** |
| traceback frame | refuses | incomplete |
| `./pkg/util.go:3:2: unused variable x` | refuses | incomplete |

`candidate.py` calls coverage first and completeness second, so today the stricter one wins on that path. A future path
that calls only completeness would accept a payload that drops a Rust panic site or a diff. That is the defect class,
still live.

**Merge today:** `invariants.diagnostic-facts` now runs the loss definition first, so the evaluation path and the
candidate path ask the same question. **Merge outstanding:** `completeness.py` is still a separate shape list. The right
direction is to make its inventory the single list - it is broader than coverage's - and have both gates read it, rather
than deleting either.

## 2. The characters-to-tokens constant: three copies, same value

`ceiling.py:30`, `harness.py:28` and `ledger.py:17` each define `CHARS_PER_TOKEN = 4`. Same value today, three places to
change it, and every report that quotes a token estimate depends on all three agreeing. Not proven to have drifted; the
risk is that one gets calibrated and the others do not.

## 3. Two recovery routes: `retrieval.py` and `artifacts.py`

`retrieval.py` maps a handle to a path and reads a window of it. `artifacts.py` keeps a SQLite index with content hashes,
session isolation and bounded views. Both exist so the model can get the original back. They are different mechanisms
rather than two copies of one rule, and I have no evidence they disagree - but they are two answers to "how do I recover
what was trimmed", and only one of them carries integrity and session scoping.

## 4. Pairs that are deliberately not duplicates

- `budgets.py` (per-project token budget with warn/block) and `caps.py` (per-session tool-call, wall-clock and repeat
  caps) are different rules over different state. The module docstrings say so and the tests separate them.
- `firewall.py` and `firewall_ext.py` are one rule engine with an extra, optional rule set. Layering, not copying.
- `compactor.py` (produces payloads) and `candidate.py` (generates, verifies, admits) are stages, not copies.
- `diagnostics.py` (parser) and `completeness.py` (shape reader) do different jobs - except that completeness keeps its
  own shape list, which is exactly what made #1 possible.

## What this list is for

The generalisable finding from cohort 6 is not "one verifier was wrong". It is that a rule can exist in several copies
and only one gets the fix, so the defect survives in whichever copy a future path happens to call. Any merge that leaves
two lists of the same shapes has not fixed it.


## Status

All four items are fixed in `docs/audit/one-rule-pass.md`, each with a test in `tests/test_one_rule.py`.
