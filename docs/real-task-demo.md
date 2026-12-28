# Real project run: python-attrs test suite

Measures how much of one real test run's output reaches the agent through `hookbrake wrap`, and checks that the failure details survive. It does not run an AI agent.

## Reproduce

```bash
git clone https://github.com/python-attrs/attrs && cd attrs
git checkout af29c2a
python3 -m venv /tmp/venv && . /tmp/venv/bin/activate
pip install -e . pytest hypothesis tiktoken
# the loop breaker below ships in 0.3.1 and later
pip install "hookbrake>=0.3.1"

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

## One agent pair on a toy task (Codex CLI)

One AI agent was run on one artificial task, once with and once without `hookbrake wrap`. This is a single pair, not a benchmark.

- Task: a small Python project with one deliberate bug (`add()` subtracts) and a 2-test suite (1 failing). The check script `run_checks.sh` prints about 167 KB / 3,000 lines of build noise before the test result. The task was to fix the failing test and verify with the check script. The test report says "same task" for both runs, not the exact prompt text; in run B the verify command was `hookbrake wrap --session armb -- ./run_checks.sh`.
- Agent: Codex CLI 0.172.0 on a ChatGPT Free account, model as reported by the CLI (`gpt-6-luna`), same in both runs. Linux container, sandbox bypassed for the container (HookBrake is not a sandbox).
- Run A, plain: fixed `add()`, 2 passed. 12,731 tokens.
- Run B, wrapped: same fix, 2 passed. 4,603 tokens. The wrapper reported 166,991 to 177 characters.
- Both runs fixed the bug and passed both tests. The fix was not compared line by line beyond that.

Token meaning and confounds:
- The token numbers are the "Tokens used" figures printed by the Codex CLI. What they include (whole session, cached input) is not established, so they are not tool-output tokens and not a verified session total.
- In run A the model redirected the check script output to a file and read only the last 8 lines, so the raw noise did not enter its context there either. The difference between 12,731 and 4,603 therefore cannot be attributed to HookBrake compacting the noise. It may also come from run-to-run variation, which one run per arm cannot measure.
- One earlier failed attempt (sandbox setup) was excluded from the pair.
- No quality conclusion follows: the bug is one line, so both runs succeeding says nothing about harder tasks. Whether HookBrake changes agent results on real projects is not measured.
- Raw session logs are kept privately and are not published here.

## Later pilots: paired and repeated Codex CLI runs (null and negative results)

All runs: Codex CLI 0.172.0 on a ChatGPT Free account, model as reported by the CLI (`gpt-6-luna`), CLI-printed "tokens used" (whole-session coverage not established), success judged by re-running the check independently after the agent finished. Small tasks, one model, tiny samples. These runs cannot rank the arms or show a cause.

Paired runs, one run per arm, three tasks (two real QuixBugs bugs, one injected pytest bug with a 139,375-character raw log). These ran on an earlier build (candidate 8381ab7e), not the code in this branch. Every run fixed its bug. Wrapped runs used more CLI-reported tokens than plain in all three pairs: 6,331 vs 5,842, 14,758 vs 12,422, 10,543 vs 7,904. Codex already truncates very large output itself, and the wrapped workflow adds a step. In the injected case HookBrake listed 37 of 275 failure-looking lines; the wrapped agent did not open the raw log and fixed the bug from those lines plus its own repository exploration, and the plain agent truncated the large output itself, so the comparison is not clean.

Repeated runs on a harder fixture with two real bugs (a pytest checkout where the compacted output had lost the expected list and the nested actual output of failed assertions):
- Matched pair on the first compactor (baseline install `hb-baseline-venv`, same narrowed pytest command in both arms): plain fixed the task in 3 of 3 runs (35,654, 39,160 and 45,486 CLI-reported tokens, median 39,160). The wrapped arm fixed it in 1 of 3: 44,280 tokens (fixed), 57,867 tokens (ended with 1 test failing) and 40,866 tokens (ended with 1 test failing). Success here means the agent's own final run showed 157 passed in its session log; it was not re-run independently by us. Two earlier runs on a broader command were not matched and are not counted.
- After the first fixes (build 2d7360a): of 6 launched wrapped runs, 2 succeeded (one late and without a token count), 2 were incomplete, 1 failed because the agent edited the tests (a failed outcome, kept in the count of launched runs, not discarded) and 1 was cut off by the time cap. Median of the 3 valid completed runs with token counts: 39,934 against 39,160 plain. No saving.
- After the fix that keeps the nested actual output (build a4c8df6, the code in this branch): 0 of 3 launched runs fixed the task. Run 1 hit an environment error (a missing dependency), run 2 edited the tests (a failed outcome), run 3 was incomplete. The time cap was changed from 118 s to 105 s plus 5 s grace for this arm, so it is not matched with the earlier arm. No reliable matched token estimate exists. In run 3 the compacted output did show the nested actual lines and the agent still did not fix the second bug. On the small log, compaction saved 27% of characters (9,497 to 6,925).

What this supports: the compactor no longer drops the expected list or nested actual output of failed assertions on the tested log shapes (checked offline by exact line match on the pilot artifact: 0 of 81 raw E lines missing, one artifact only, plus a 750-log fuzz and 84 sentinel cases by a separate reviewer). What it does not support: any claim that HookBrake improves task success or lowers total tokens.

## Not measured

- The agent runs above are pilots, not a matched comparison on a current build: the arms are small, not all of them are matched, and several ended in an environment error, an edited test or the time cap. Nothing here supports a claim that HookBrake improves task success or lowers whole-session tokens, and no whole-session token total is claimed.
- Tokens are counted with one OpenAI tokenizer; other models count differently.
- One project, one machine, one run.
