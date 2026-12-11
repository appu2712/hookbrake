## What this changes

## Why

## Checks

- [ ] No runtime dependencies added (`dependencies = []` in `pyproject.toml` is still empty)
- [ ] Tests added or updated, and `python -m pytest -q` passes locally
- [ ] A new feature is off by default, fail-safe (an error skips it and the command still runs) and switchable on its own with `HOOKBRAKE_DISABLE`
- [ ] No secrets, tokens or personal data in the diff or the fixtures
- [ ] README and CHANGELOG updated when behaviour or a claim changed
- [ ] Hook overhead still small (`python benchmarks/run_benchmarks.py`)
