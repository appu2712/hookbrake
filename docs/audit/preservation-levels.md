# Preservation levels: what each strategy promises, and what was proven

Sixth directive P05. One row per strategy that can replace a model-visible payload, the preservation level it claims,
what that claim means, and the test that holds it. A level is a promise about facts, not about size: size is the
admission gate's problem, and it is measured separately by `tools/measure_strategies.py`.

Levels are the directive's (`src/hookbrake/candidate.py`): `lexical-lossless`, `artifact-recoverable`,
`diagnostic-facts`, `lossy`. Only the first three may be admitted automatically; `lossy` is default-off.

| Strategy | Level | What the level promises | Proven by |
| --- | --- | --- | --- |
| `native` | byte-exact | the payload is what the command produced; nothing is rewritten | `test_p05_preservation_adversarial.py::test_pass_through_is_always_available` |
| `log_dedup`, `head_tail` (digest) | diagnostic-facts | every decisive diagnostic line survives, or the digest declines; a middle-cut that removes an expected/actual pair is refused | `test_p05_preservation_adversarial.py` (three thresholds), `test_parsers` completeness checks |
| `diagnostics-events` | diagnostic-facts | every parsed event is represented with identity, severity, location, expected/actual and unknown regions preserved | `test_p05_indexed_adversarial.py::test_the_events_candidate_keeps_the_decisive_value` |
| `diagnostics-indexed` | artifact-recoverable | the index names only what the original contains, its count matches the original's parsed events, and an artifact holding the original makes the detail retrievable | `test_p05_index_artifact_contract.py` (six cases), `test_p05_indexed_adversarial.py` |
| `json` shape | lexical-lossless | identical lexemes, values, ordering and numeric spellings; only insignificant whitespace removed | `test_fourth_directive.py` (JSON section), `test_shapes` |
| `diff` shape | lossy | every changed line kept, context elided; recoverable only through the artifact | `test_shapes`, artifact tests |
| `diagnostics` shape (the dispatcher's name for the event renderer) | diagnostic-facts | every parsed event represented; the shape returns the most compact fact-complete candidate and nothing else | `test_diagnostics.py`, `test_p05_indexed_adversarial.py` |
| `table` shape | lossy | headers and dialect preserved, rows elided; recoverable only through the artifact | `test_shapes` |

## What is proven, and what is not

- The digest and the event renderer have adversarial proof on the failure that already happened once (decisive values
  buried mid-block), not only on happy-path fixtures.
- The index is verified against its references and its artifact, and is **not enabled**: on every fixture measured it
  loses to the simpler digest (2,746 characters against 1,399 on a 6,697-character log), and enabling it would add a
  pointer the model acts on.
- The two `lossy` shapes are `lossy` by declaration and are not admitted automatically; their row states what a reader
  loses, which is the point of stating a level rather than a percentage.
- Nothing here says a strategy is *cheaper in provider tokens*. That needs the live harness, which is BLOCKED.
