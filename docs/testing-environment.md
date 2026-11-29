# Test environment and reproducibility

How HookBrake's results were produced, and how to reproduce them. Fields that
cannot be verified are omitted rather than invented.

## 1. Local test runs

- OS: Linux, kernel 7.3.4, x86_64 (verified with `uname` on 2026-11-29).
  CPU, RAM and disk figures are not reported: the local runs are functional
  correctness tests (pass/fail, test counts), and hardware performance was not
  benchmarked.
- Python: 3.10.12
- Packages present for testing: pytest 9.2.0 (full-suite runner only),
  tomli 2.5.0 (optional: enables full TOML parsing on Python 3.10; without it a
  basic built-in fallback is used and the full-parser tests skip; the package
  itself has no required dependencies). Offline token counting used
  tiktoken 0.14.0 (not a test dependency).
- Test runner A (CI runner): `PYTHONPATH=src python3 -m unittest discover -s tests`
  - 497 tests (on main after the `load_tests` change; the v0.3.1 tag predates it
    and discovers 475 there - the 22 module-level tests run only under pytest on
    that tag; this is a coverage addition, not a retroactive change to what
    v0.3.1's CI covered). The 22 plain module-level functions (13 in
    tests/test_audit_outcomes.py, 9 in tests/test_clip_line_no_growth.py) are
    exposed to unittest through each module's `load_tests` hook, so unittest
    and pytest collect the same 497 tests and the 15-job CI matrix covers all
    of them.
  - Skip count varies by platform, Python version, privilege and optional
    packages: tests gated on POSIX or on a non-root user skip on Windows or
    when run as root, and the full-TOML tests skip when no full parser is
    installed (local Linux non-root run with tomli: 0 skips; per-job skip
    counts are in each CI job's log).
- Test runner B (full suite): `PYTHONPATH=src python3 -m pytest`
  - The same 497 tests, all passing, plus 4,604 subtests (loop-based
    parametrized/property checks inside tests; a failing subtest fails its
    parent test).
- Test vs subtest: a **test** is one collected test function or method. A
  **subtest** is one independently asserted iteration inside a test (loop-based
  parametrized/property checks); a failing subtest fails its parent test.

## 2. GitHub Actions CI (release gate)

- Workflow: `.github/workflows/ci.yml`
- Runners: GitHub-hosted. Resolved images observed in the "Set up job"
  logs of the PR CI runs (identical across both runs; per the job logs, not
  independently re-checked):

  | PR CI on head | Label | Observed image | Observed OS | Image version |
  | --- | --- | --- | --- | --- |
  | d5bce0874f642ff76e75fb20e57c089d0f33bfed | ubuntu-latest | ubuntu-26.04 | Ubuntu 26.04.1 LTS | 20261122.9.1 |
  | d5bce0874f642ff76e75fb20e57c089d0f33bfed | windows-latest | windows-2025-vs2026 | Windows Server 2025 Datacenter 10.0.26100 | 20261123.321.1 |
  | d5bce0874f642ff76e75fb20e57c089d0f33bfed | macos-latest | macos-26-arm64 | macOS 26.7.2 (arm64 per image name) | 20261123.0526.1 |
  | dce037094a6325061f4ec47b68bf6f39af8ebf02 | (same three) | identical to above | identical to above | identical to above |

  Runner version 2.338.2 in both runs. GitHub's published standard
  specifications for these labels
  (https://docs.github.com/en/actions/reference/runners/github-hosted-runners,
  retrieved 2026-11-29) describe the label, not a per-run guarantee, and are
  context only. `-latest` labels move over time; the rows above are the
  historical record for these specific runs.

  Observed job logs:
  - https://github.com/appu2712/hookbrake/actions/runs/46256975706/job/141327681168 (ubuntu)
  - https://github.com/appu2712/hookbrake/actions/runs/46256975706/job/141327681469 (windows)
  - https://github.com/appu2712/hookbrake/actions/runs/46256975706/job/141327681465 (macos)
  - https://github.com/appu2712/hookbrake/actions/runs/46259405872/job/141335382490 (ubuntu)
  - https://github.com/appu2712/hookbrake/actions/runs/46259405872/job/141335383001 (windows)
  - https://github.com/appu2712/hookbrake/actions/runs/46259405872/job/141335382613 (macos)
- Matrix: 3 OS x Python 3.10, 3.11, 3.12, 3.13, 3.14 = 15 jobs
- Commands per job: `pip install .`, then `python -m unittest discover -s tests -v`,
  then a CLI smoke check (`hookbrake --version`, `compact --help`, `audit --help`)
- Gate applied for the v0.3.1 release (historical record, verified by the
  release operator): all 15 jobs green on the exact pull-request head commit
  d5bce08 (CI run 46256975706), then merge. The release tag points at the
  resulting merged main commit 2f96b1b, whose tree was verified identical to
  the green PR head.

## 3. Browser comparison runs (ChatGPT web)

- Environment: ChatGPT Free tier, signed-in account, Temporary chats (per the
  tester's run notes). Client device specifications were not recorded and are
  not used for any claim: these runs measured answer correctness and turn
  counts only, never timing or billed tokens.
- Model: not selected by us; the UI does not name it. Results must not claim a
  specific model.
- Token accounting is not visible in this environment, so runs there measure
  answer correctness and turn counts, never billed tokens.
- Status as of 2026-11-29: completed one extraction-QA pair (raw vs compacted
  log, diagnostic questions) and one synthetic paired repair pilot (4 chats,
  patch correctness scored against a hidden oracle; strict result: raw arm 2/2
  applicable-correct patches, compacted arm 1/2, the failure being a
  semantically correct fix in a malformed diff). Both are small synthetic
  measurements, not real-job or cost evidence.
- Offline token counts used `count_tokens.py` / `count_tokens_pilot.py` with
  the encodings named beside each number (o200k_base, cl100k_base). They
  measure payload size only, not what any provider billed.

## 4. Reproduction

1. `git checkout main` for the current suite, or a tagged release such as
   `git checkout v0.3.1` (counts there differ - see the note in section 1)
2. `python -m pip install .` (Python 3.10-3.14; no required dependencies)
3. CI-equivalent: `PYTHONPATH=src python3 -m unittest discover -s tests`
4. Full suite: `python -m pip install pytest` (and `tomli` on Python 3.10 for
   the full-TOML tests), then `PYTHONPATH=src python3 -m pytest`
5. Browser comparisons: the fixtures, questions and tester procedure are not
   publicly archived at this time, so those runs cannot be reproduced from
   public material until the fixtures can be published safely.
