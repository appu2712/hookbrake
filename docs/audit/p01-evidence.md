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

### P01-4 · The fitted profit curve was cited as evidence · CONTAINED
- Two reported variants (`0.978·e^(−0.64X)`, `0.975·e^(−0.70X)`), no training rows in the repository, so neither can
  be reproduced. `profit.FIT_PROVENANCE` now records it as unsupported; `profit_gate` stays off by default.
- Contained, not fixed: the curve still exists and could be switched on. Removing it entirely is a decision for the
  maintainer once the counted rows are recovered.

## Still open in P01

- **DecisionRecord field set** (directive 5.3). The hook path records `action`, `channel`, `delivery`, `gross_chars`,
  `overhead_chars`, `chars_saved`, `provider_usage_tokens=None`; the directive's full field list (capability contract
  id, parser version, rendered hash, memory-limit flags, artifact ref, verification reasons) is not yet one record.
- **Tokenizer calibration** (5.2). `tools/measure_tokenizer_error.py` needs tiktoken and a network fetch for its
  encoding files; not run in this phase, so the calibration table in the fourth-directive handover stands unreproduced.
- **Packaging smoke** (00.4, 12.5): wheel build and a clean-venv install from the wheel are not yet run here.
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
| Suite | `python -m pytest -q` → 1569 passed, 5 skipped, 5357 subtests, 82.7 s |
| Probe | `HB_SRC=<tree>/src python3 tools/p01_measure.py` (before and after output quoted above) |
| Supplied records | `hookbrake-full-analysis-8bf95823.txt` received 15 Dec 2026; `hookbrake-directive-4-handover-CORRECTED.md` not in the repository and not supplied, so its SHA-256 cannot be verified and no attempt was made to reconstruct it |
