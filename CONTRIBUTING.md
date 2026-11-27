# Contributing to HookBrake

Thanks for contributing! HookBrake intentionally stays **zero-dependency** (pure Python >= 3.10 standard library) so hook invocations finish in a few milliseconds on every tool call.

## Local Setup

```bash
git clone https://github.com/appu2712/hookbrake.git
cd hookbrake
python -m pip install -e .
python -m unittest discover -s tests -v
```

## Guidelines
1. Keep runtime dependencies empty (`dependencies = []` in `pyproject.toml`).
2. Add deterministic unit tests for every new firewall rule, secret pattern, compactor strategy, or log parser.
3. Verify hook execution stays fast (< 50ms) and cross-platform (Linux, macOS, Windows).
