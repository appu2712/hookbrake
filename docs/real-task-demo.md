# Real project run: python-attrs test suite

Measures how much of one real test run's output reaches the agent through `hookbrake wrap`, and checks that the failure details survive. It does not run an AI agent.

## Reproduce

```bash
git clone https://github.com/python-attrs/attrs && cd attrs
git checkout af29c2a
python3 -m venv /tmp/venv && . /tmp/venv/bin/activate
pip install -e . pytest hypothesis tiktoken
# the loop breaker below needs this branch; PyPI 0.3.0 does not have it
pip install "git+https://github.com/appu2712/hookbrake@review/outcome-aware-retry"

# raw output
python -m pytest -v -p no:cacheprovider tests > /tmp/raw.txt 2>&1

# same command through HookBrake
hookbrake wrap -- python -m pytest -v -p no:cacheprovider tests > /tmp/wrapped.txt 2>&1

python - <<'PY'
import tiktoken
enc = tiktoken.get_encoding("o200k_base")
for name in ("raw", "wrapped"):
    text = open(f"/tmp/{name}.txt", encoding="utf-8", errors="replace").read()
    print(name, len(text), "chars", len(enc.encode(text)), "tokens")
PY
```

Pin the project at commit af29c2a. The failing tests depend on the environment. The 3 failures recorded below came from a checkout whose version string was "dev1". A fresh full clone with tags on 2026-11-28 gave 1416 passed, 15 skipped, 1 xfailed and no failures, with raw 134,076 chars / 1,455 lines / 38,390 tokens and wrapped 2,358 / 32 / 679 (one run). The numbers below are from the first environment.

## Result recorded on 2026-11-28

Environment: Linux, Python 3.10.12, tiktoken 0.14.0 `o200k_base`. The run gives 3 failed, 1413 passed, 15 skipped, 1 xfailed. The 3 failures come from the version string "dev1" breaking `int()` in `src/attr/_version_info.py`.

| | Chars | Lines | Tokens |
| :--- | ---: | ---: | ---: |
| Raw output | 138,559 | 1,582 | 39,651 |
| Through `hookbrake wrap` | 3,793 | 58 | 1,036 |

- 97.4% fewer tokens (97.3% fewer characters) for this one command.
- Kept: all 3 failing test ids, all 3 `E ValueError: invalid literal for int() ...` lines and the summary line, checked by exact line match against the raw log.
- Cut: 1,420 passing-test lines and the middle of each of the 3 tracebacks (36, 22 and 24 lines omitted). The full log is saved under `~/.hookbrake/artifacts/` and the path is printed in the footer.

## Loop breaker on a failing command

Needs the branch install above. A command that always fails:

```bash
for i in 1 2 3 4; do hookbrake wrap --session demo2 -- python -c "import sys; print('boom'); sys.exit(1)"; echo "call $i exit $?"; done
```

With the repository unchanged: calls 1 and 2 ran (exit 1). Calls 3 and 4 were blocked with exit 2 and the command did not run. After a new file was added to the repository, the next call ran (exit 1). Checked in a fresh virtualenv with the branch installed, 2026-11-28. The caller was a script, not an agent.

An earlier run of the same behavior used `pytest -q tests/test_packaging.py` in the first environment, where it failed; in the fresh clone that test passes, so use the command above.

## Not measured

- No AI agent was run. There is no whole-session token total, no task-success comparison and no check of whether an agent does better or worse with HookBrake.
- Tokens are counted with one OpenAI tokenizer; other models count differently.
- One project, one machine, one run.
