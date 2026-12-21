# Contributing to HookBrake

Thanks for contributing! HookBrake intentionally stays **zero-dependency** (pure Python >= 3.10 standard library) so hook invocations finish in a few milliseconds on every tool call.

## Local Setup

```bash
git clone https://github.com/appu2712/hookbrake.git
cd hookbrake
python -m pip install -e .
sh scripts/preflight.sh          # the whole suite and both corpora, before every push
```

`scripts/preflight.sh` is the gate. Run it instead of a list of test files: on 21 December a release
was reported green four times over four hand-written file lists, and the attack-corpus gate was in
none of them (see `docs/audit/DEFECTS.md` section 15).

## Guidelines
1. Keep runtime dependencies empty (`dependencies = []` in `pyproject.toml`).
2. Add deterministic unit tests for every new firewall rule, secret pattern, compactor strategy, or log parser.
3. Verify hook execution stays fast (< 50ms) and cross-platform (Linux, macOS, Windows).

## Commit attribution

Commits made before 10 December 2026 were authored by the project's agent working on Aprameya's behalf, and some of them carry placeholder email addresses (`noreply@users.noreply.github.com`, `aprameya@users.noreply.github.com`, `instinct@users.noreply.github.com`) that happen to belong to unrelated GitHub accounts. That is why the repository's contributor list shows names that have no part in this project: those commits are agent work, and nobody behind those addresses has access to the repository.

Commits from 10 December 2026 onward are authored as `Aprameya Acharya <114239877+appu2712@users.noreply.github.com>`, which resolves to the maintainer's account.
