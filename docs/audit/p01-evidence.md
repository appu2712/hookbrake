# P01 evidence: exact pass-through, admission and accounting

Sixth directive (15 Dec 2026), P00 and P01. Written against the pinned baseline named below; every claim here names
the commit, the probe or the test that supports it. Nothing here is a provider token measurement.

## Pinned baseline

| Item | Value |
| --- | --- |
| Repository | https://github.com/appu2712/hookbrake |
| Branch | `review/audit-phase-a-arm-wiring` |
| Baseline commit | `bf55aa8c37cc9f637d27f5382a3ab8cdaaa6ba69` |
| Restored from | Drive file `1bvRkCRe1r3Ppmij-HW_WTllQIJNcr2bC`, `hb-handover-arm-wiring-bf55aa8.zip`, SHA-256 `b85b766b9c8fc33aa1fde877e9ec84b56cca14c1a869292093dac7e13e1e0ecf`, git bundle head verified against the stated commit |
| Work branch for this phase | `directive6/p01` (local only; this environment has no push credentials) |
| Ancestry | `bf55aa8` is 8 commits past `10bd6f0`, which is 53 past `main` (`df5e974`) and 63 past tag `v0.5.2` |
| Baseline suite | `python -m pytest -q` → **1554 passed, 5 skipped, 5357 subtests** in 82.5 s, Python 3.10.12, Linux, fresh venv, editable install |
| Suite after P01 | **1569 passed, 5 skipped, 5357 subtests** in 82.7 s, same environment |
| PyPI | latest published is 0.5.1; GitHub tags stop at v0.5.2; source says 0.5.3 |

Test counts are local test results, not tokens. No provider usage was available anywhere in this phase, and
`provider_usage` is `None` in every row this phase produced.

## Findings closed in P01

Status vocabulary is the directive's. `FIXED_TESTED` means a reproducible regression plus the full suite, scoped to
this platform.

### P01-1 · The hook credited a saving on a host that cannot deliver a replacement · FIXED_TESTED
- Baseline evidence: `HB_SRC=<bf55aa8>/src python3 tools/p01_measure.py` → Gemini AfterTool returned
  `decision: deny` with a 25,377-character compressed result as the reason, and `hook_accounting` recorded
  `chars_saved=29255`. The deny route reports the tool as failed, so a successful command was marked failed to deliver
  a shorter payload.
- Expected: directive 03.8 and 5.1 — deny must never simulate successful compression; a host with no replacement
  channel gets a passthrough and no claim.
- Fix (`9579d51`): `adapters.replacement_channel(event, purpose)` and `adapters.replacement_evidence(event)`;
  Gemini's deny is a security channel only; `cli.py` records `action`, `channel` and `delivery` and never credits a
  payload the host cannot use. Codex and Antigravity already returned before the pipeline ran; that is now pinned.
- After: Gemini returns no replacement and records `chars_saved=0, action=passthrough, channel=none`.
- Tests: `tests/test_p01_replacement_channels.py` (11), plus the Gemini contract pair in
  `tests/test_adapter_contracts.py`. The new tests cannot run at `bf55aa8` because the helper they import did not
  exist there; the probe output above is the RED fixture for that revision.
- **The security exception is a deliberate trade, not a workaround.** On Gemini, redaction still uses the deny route
  because there is no other way to change the result on that host. Its cost, named: the tool is reported as failed
  even though it succeeded, so the agent may retry a command that worked, and the user sees a failed tool call. That
  costs one call. The alternative costs a credential in the model's context and the provider's logs, which cannot be
  undone. The record distinguishes the two uses (`action=deny-for-security` versus `action=passthrough`) so nothing
  downstream can mistake a security deny for an optimisation.

### P01-2 · The recovery pointer printed the artifact's absolute path into model context · FIXED_TESTED
- Baseline evidence: same probe — `recovery_pointer` default `'path'`, and every host's model-visible note carried
  the absolute path (`absolute path present: True`).
- Expected: directive 04.2/5.5 and the maintainer's decision — no private OS path in model context.
- Fix (`8c0e623`): default `"handle"`; the note is built through `_pointer_display` so it says
  `recover: hookbrake artifact <id>`; a repo config may still tighten but not loosen.
- After: `recovery_pointer` default `'handle'`, `absolute path present: False`.
- Side defect found while doing it: `wrapper._POINTER_RX` matched only the path form, so a handle-mode session was
  silently dropped from the `P(retrieval)` denominator the net-benefit controller reads. The pattern now matches both.
- Tests: `tests/test_p01_replacement_channels.py::test_the_default_pointer_puts_no_filesystem_path_in_model_context`,
  `::test_the_default_recovery_pointer_is_handle`, `tests/test_session_terms.py::test_pointer_event_is_written_when_a_pointer_was_emitted`.

### P01-3 · The streaming path merged stderr into stdout · FIXED_TESTED
- Baseline evidence: `wrapper._run_stream` started the child with `stderr=subprocess.STDOUT` and the module docstring
  said "stdout+stderr merged like a terminal"; `execution.MERGED_HOSTS` declared `terminal-stream`.
- Expected: directive 5.1.1 and 5.1.8 — the two streams preserved independently.
- Fix (`8353357`): two pipes, a reader thread for stderr, redacted in place, never digested or held, nothing claimed
  for it; `terminal-stream` removed from `MERGED_HOSTS` because that merge no longer happens.
- Tests: `tests/test_p01_stream_separation.py` (3), `tests/test_execution_contract.py::test_stream_mode_no_longer_merges_the_two_streams`.

### P01-3b · Cursor: one channel observed once, a different channel emitted · OBSERVED_STATIC
- What is emitted: `modified_output`, the field Cursor's hooks documentation implies but does not list (C20).
- What was observed live, once (14 Dec 2026): Grok Build's own contract,
  `hookSpecificOutput.updatedToolOutput` written to `.grok/hooks`, with `updatedMCPToolOutput` as the MCP alias. A
  15,982-character MCP result came back as 5,372 and the model then globbed an artifact path that exists only in the
  replacement's footer, so it can only have read the replacement.
- What was never observed: the Cursor-branded `updated_mcp_tool_output` in `.cursor/hooks.json`. On that build the
  engine refused `.cursor/hooks.json` outright because `cursor_hook_entries` was off.
- Consequence for the record: `adapters.OBSERVED_DELIVERY` holds the observation keyed by channel, and
  `replacement_observed()` names it next to the emitted field's own `delivery=unverified`. A live observation of one
  channel is not evidence for another, so the emitted field is not upgraded by it.
- Test: `tests/test_p01_replacement_channels.py::test_cursor_delivers_but_the_record_says_the_delivery_is_unverified`.

### P01-5 · Grok Build adapter: the only channel with a live observation · PREPARED, NOT VERIFIED
- Why: `hookSpecificOutput.updatedToolOutput` via `.grok/hooks` is the one replacement channel in this project that
  a live model was seen to act on (14 Dec 2026: 15,982 -> 5,372 characters, and the model then globbed an artifact
  path that exists only in the replacement's footer). The Cursor-branded field this project emits today has never
  been observed working.
- What is built: `HarnessType.GROK`; the post-tool shape above with `updatedMCPToolOutput` as the MCP alias;
  `install --grok` writing `<project>/.grok/hooks`; `delivery=observed-live-once` and `observed=grok-build:...` in
  the record, which is the only place that word appears.
- What is NOT established: the file's own schema and the pre-tool shape are assumed to match the other project
  adapters, and nothing here has been re-run against a live engine. The one observation cannot be repeated until
  the Cursor pool resets.
- Consequence: the adapter is disabled by default. `install --grok` refuses and writes nothing unless
  `HOOKBRAKE_GROK_EXPERIMENTAL=1` is set, and its success line says experimental and not re-verified.
- Tests: `tests/test_p01_replacement_channels.py::test_grok_emits_the_observed_contract`,
  `::test_grok_mcp_tool_also_gets_the_mcp_alias`, `::test_the_grok_adapter_is_disabled_until_the_operator_opts_in`.

### P01-4 · The fitted profit curve was cited as evidence · CONTAINED
- Two reported variants (`0.978·e^(−0.64X)`, `0.975·e^(−0.70X)`), no training rows in the repository, so neither can
  be reproduced. `profit.FIT_PROVENANCE` now records it as unsupported; `profit_gate` stays off by default.
- Contained, not fixed: the curve still exists and could be switched on. Removing it entirely is a decision for the
  maintainer once the counted rows are recovered.

## P01 continued: the decision record, the sdist, and P02's offline arm check

### The DecisionRecord field set (5.3) · IMPLEMENTED
`src/hookbrake/decision.py` holds one typed record with the directive's field set (`FIELDS`, held to the dataclass by
a test), `unknown_fields` so an absence is visible rather than inferred, and `for_hook` / `for_candidate` builders.
The hook path writes one `decision_record` metric per decision, carrying host, mode, capability contract, config hash,
strategy, security action, note length, baseline and selected bytes, signed net, token basis, artifact ref,
admission basis, actual action and rendered hash. Fields a hook cannot fill (raw byte counts, parser version,
verification status, provider usage) are null, and `unknown_fields` names them. `token_count_basis` is
`characters-only` on this path: a character count is never written as a token count.
Tests: `tests/test_decision_record.py` (6), including one that drives the real hook and reads the stored record.

### Tokenizer calibration · REPRODUCED (was BLOCKED, authorized 15 Dec 2026)
With `tiktoken` 0.14.0 installed and its encoding files fetched once (3.5 MB cached under `/tmp/data-gym-cache`),
`python tools/measure_tokenizer_error.py gpt-4o` reproduces the fourth directive's table exactly: n=16, median
absolute error 14.6%, worst 89.5%, signed range -43.5% to +89.5%, per-class medians cjk 89.5%, emoji 41.7%,
source_code 6.6%, structured 14.7%, unicode 18.6%. The bias is content-class dependent, structured data is the one
class the heuristic understates, and CJK is overestimated by nearly 2x. Nothing here is a provider token count: it is
the heuristic versus one exact local tokenizer on a payload.
Side effect worth knowing: with the extra installed, three tests that skip without it now run (suite skips went from
5 to 2).

### Tokenizer calibration, earlier state · BLOCKED
Reproducing the fourth directive's error table needs `tiktoken` and its encoding files (about 3.6 MB fetched from
OpenAI's public blob storage on first use). The directive requires an optional tokenizer install and its asset fetch
to be explicitly authorized, and no such authorization exists in this task, so the table in
`docs/audit/directive-4-handover.md` stands unreproduced. Exact command when authorized:
`pip install "hookbrake[tokenizers]" && python tools/measure_tokenizer_error.py gpt-4o`.

### The sdist · DONE
`python -m build --sdist` → `hookbrake-0.5.3.tar.gz` (560,617 bytes); installed into a fresh venv from the sdist;
`hookbrake --version` 0.5.3; `install --grok` refused with the experimental message, as designed.

### P02 offline arm differentiation · DONE, and the collapse is closed
Template factoring now has its own switch (`diagnostics.TEMPLATES_ENABLED`, plus a `templates=` argument on
`diagnostics.candidates`). The harness turns it **off** for every arm that does not declare it, so
`template-factoring` is a real configuration rather than a label, and `diagnostic-engine` differs from it because of
the mechanism, not because of a threshold. `harness.KNOWN_COLLAPSES` is now empty and a test asserts no pair
collapses at all. The product default is unchanged (`TEMPLATES_ENABLED = True`); only the arm's configuration
differs.
Whether the two mechanisms *pay* differently is a separate question this phase does not answer: that needs the live
harness, and the offline check only proves the arms are now different mechanisms.

### P02 offline arm differentiation, first pass
`harness.arm_signature()` resolves every arm to the settings it actually produces; `collapsed_pairs()` and
`undeclared_collapses()` make the harness self-checking, and `compare()` now refuses a ratio between two arms that
resolve identically instead of printing a number that measures nothing.
Result at this commit: **9 distinct signatures out of 10 arms, one declared collapse** —
`diagnostic-engine` and `template-factoring` both declare a feature that reaches the diagnostics path through the
same switch (`compact_shapes`), so they are one arm until the template factoring gets a switch of its own. The pair
is declared in `harness.KNOWN_COLLAPSES` with that reason; a test fails if a second collapse appears or if the
declared one stops collapsing.
The no-op control is asserted, not assumed: with compaction and redaction off, the wrapped run is byte-identical to
the unwrapped command on stdout, stderr and exit status.
Tests: `tests/test_p02_arm_differentiation.py` (9).

## P04 (started): D1 and the bounded recovery route

**D1 — `retrieve` was unbounded while the artifact store was bounded · FIXED_TESTED.** The pointer a compacted output
offers is the model-facing recovery route, and it printed the entire raw log. `retrieval.read_window` plus
`retrieve --offset/--limit` bound it to 20,000 characters by default, always report the total, and continue exactly
(`offset + len(window)`); `--full` is the explicit operator export, and `--out` still writes the whole file.
Tests: `tests/test_p04_bounded_retrieval.py` (10): bounded default with total, exact pagination reconstructing the
stored text, explicit `--full`, JSON window fields, traversal-shaped handles refused, a symlink in the store not
followed, missing artifact, non-UTF-8 artifact, redaction persistence (the store returns the redacted text, never the
secret), invalid window refused.
Not covered by this file, and where they live instead: cross-session refusal, private file modes and store-integrity
checks are in `tests/test_artifact_security_current.py` (9); atomic write and retention in
`tests/test_artifact_writer.py`. Cancellation and resource caps on the retrieve path are **not** covered and remain
open.

### P01 continued (second pass)

**The wrapper's record sites now write the same schema · IMPLEMENTED.** `wrapper._record_decision` builds a
`DecisionRecord` from the wrapper's candidate dict and writes one `decision_record` metric per decision on both the
hold and the stream paths, with `host="wrapper"`, the mode naming the path, and provider usage null. It is a mechanical
change: both sites already had the record dict in scope. Test:
`tests/test_decision_record.py::test_the_wrapper_writes_the_same_schema` (drives a real wrapped command and reads the
stored row).
Two consequences worth knowing: `tests/test_stream_invariants.py` used to take the last metric row, and the decision
record is now written after the accounting row, so that helper now selects `post_processed` explicitly; and the
decision row deliberately carries no `chars_saved` of its own, because `state.get_lifetime_stats` sums that column
across every non-loop event and a second copy would double-count every saving.

**Cancellation and resource caps on the retrieve path · DONE.** `MAX_LIMIT_CHARS` (200,000) refuses an oversized
window and points at `--full`; an offset past the end returns nothing with a notice instead of wrapping; a
`KeyboardInterrupt` during the read exits 130 with "retrieve cancelled". Tests: three more in
`tests/test_p04_bounded_retrieval.py` (13 total). With those, every item on the P04 list you gave has a test:
roundtrip, bounded range and pagination, traversal, symlink, corrupted and missing artifact, redaction persistence,
atomic concurrency and retention (existing `test_artifact_writer.py`), cross-session refusal (existing
`test_artifact_security_current.py`), and cancellation and caps (new).

## Still open in P01

- **DecisionRecord field set** (directive 5.3). The hook path records `action`, `channel`, `delivery`, `gross_chars`,
  `overhead_chars`, `chars_saved`, `provider_usage_tokens=None`; the directive's full field list (capability contract
  id, parser version, rendered hash, memory-limit flags, artifact ref, verification reasons) is not yet one record.
- **Tokenizer calibration** (5.2). `tools/measure_tokenizer_error.py` needs tiktoken and a network fetch for its
  encoding files; not run in this phase, so the calibration table in the fourth-directive handover stands unreproduced.
- **Packaging smoke** (00.4, 12.5): done for Linux. `pip wheel --no-deps` built
  `hookbrake-0.5.3-py3-none-any.whl`; a fresh venv installed from that wheel and ran `hookbrake --version` (0.5.3),
  `config get recovery_pointer` (`"handle"`, default `"handle"`) and a pre-tool `rm -rf /` through the real entry
  point, which denied with `[hookbrake:destructive-rm]` and exit 2. Not done: sdist, and an install on a machine
  without the source tree present beyond the fresh venv used here.
- **Platform matrix**: Linux only. Windows and macOS execution contracts remain BLOCKED in this environment.
- **Provider accounting** (5.3): no host reports usage on any surface reachable here, so every provider figure stays
  null. Nothing in this phase changes the standing position that no live host has measured a saving.

## Evidence manifest

| Field | Value |
| --- | --- |
| Phase | P01 |
| Baseline commit | `bf55aa8c37cc9f637d27f5382a3ab8cdaaa6ba69` |
| Candidate commits | `9579d51`, `8c0e623`, `8abf000`, `c263f22`, `8353357` on `directive6/p01` |
| Fixtures | `tests/test_p01_replacement_channels.py::_big_log` (79,015 characters), `tools/p01_measure.py` (same generator) |
| Config | fresh `HOOKBRAKE_HOME` per probe, all defaults |
| Platform | Linux, Python 3.10.12, pytest 9.2.0, tiktoken absent |
| Suite | `python -m pytest -q` → 1569 passed, 5 skipped, 5357 subtests, 82.7 s (re-run after the Cursor evidence change: 1569 passed, 83.9 s) |
| Wheel smoke | `hookbrake-0.5.3-py3-none-any.whl` built from the candidate tree, installed in a fresh venv, `--version` 0.5.3, pre-tool deny on `rm -rf /` with exit 2 |
| Probe | `HB_SRC=<tree>/src python3 tools/p01_measure.py` (before and after output quoted above) |
| Supplied records | `hookbrake-full-analysis-8bf95823.txt` received 15 Dec 2026; `hookbrake-directive-4-handover-CORRECTED.md` not in the repository and not supplied, so its SHA-256 cannot be verified and no attempt was made to reconstruct it |
