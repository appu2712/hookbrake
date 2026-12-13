# Agent benchmark: bare vs HookBrake on five large-output tasks

A paired run of the same coding tasks, once with plain shell commands and once with every command wrapped in
`hookbrake wrap`. It prints what each arm cost in tokens, at list prices, and whether the task passed.

This is the harness behind the five-task comparison. It is packaging, not new evidence: the published numbers
stay in [docs/measured-results.md](../docs/measured-results.md), and nothing here recomputes or replaces them.

## What it measures

- **Model tokens** the provider billed, per arm (prompt + completion, from the API's own `usage`).
- **Tool output** the model was given, in characters, per arm.
- **Whether the task passed**, using each fixture's own check command.
- **Wall time** per arm.
- **Cost**, as a list-price equivalent from the price table in `agent_bench.py` (override with `--prices`).

The two arms differ in one place only: the hookbrake arm runs each shell command as `hookbrake wrap -- bash -lc "<cmd>"`,
so the model sees what HookBrake would have shown it. Nothing else in the loop changes.

## What you need

- Python 3.10+, `git`, and `node` (the `jsbf` fixture is a Node project).
- HookBrake installed and on `PATH`: `pip install -e .` from the repository root.
- An API key for any OpenAI-compatible endpoint. The default base URL is OpenRouter; OpenAI or any compatible
  endpoint works by changing `--base-url` and `--model`.
- A model id that exists today. **Model ids move**: free ones are added and retired every few weeks, so if the
  default is gone the first request fails with a 404 from the provider. List what is available right now with
  `curl -s https://openrouter.ai/api/v1/models | jq -r '.data[].id' | grep free` and pass one with `--model`.

## One command

```bash
export OPENROUTER_API_KEY=...          # your own key; nothing is sent anywhere else
python benchmarks/agent_bench.py --task all --arm both
```

That runs all five tasks, both arms, one run each, and writes `bench-results.json` plus a summary table.

## Flags

| flag | default | what it does |
| :--- | :--- | :--- |
| `--task` | `all` | one fixture name, or all five |
| `--arm` | `both` | `bare`, `hookbrake`, or `both` |
| `--model` | `nvidia/nemotron-3-ultra-550b-a55b:free` (or `$BENCH_MODEL`) | model id sent to the endpoint; see the note on moving ids above |
| `--base-url` | `https://openrouter.ai/api/v1` (or `$BENCH_BASE_URL`) | OpenAI-compatible base URL |
| `--api-key-env` | `OPENROUTER_API_KEY` | which environment variable holds the key |
| `--max-turns` | `12` | tool-call rounds before the run is stopped |
| `--prices` | OpenRouter's live pricing | JSON file of `{model: {prompt, completion}}` per-million prices, overriding the snapshot |
| `--out` | `bench-results.json` | where the per-run rows are written (after every row, so a crash keeps the ones already done) |
| `--transcripts` | `bench-transcripts` | one file per run: every turn, every command, and what came back |
| `--keep` | off | keep the temp working copies for inspection |

## How long, and what it costs

Wall time depends on the model and the endpoint. A free model is slow and costs nothing; a paid model is faster
and costs whatever the provider charges for the tokens in `bench-results.json`.

The harness prints wall time per arm as it goes.

Cost comes from real prices, not a table typed into the code. At run start it fetches
`https://openrouter.ai/api/v1/models` (public, no key) and builds the price map from it. The snapshot is cached
outside the repository, in `$HB_BENCH_CACHE` (default `~/.cache/hookbrake-bench`), so a benchmark run leaves the
working tree clean; the committed snapshots under `benchmarks/pricing/` are the offline fallback, and if the fetch
fails the newest one is used and the run prints which. The run always prints the pricing line it used, for example:

```
pricing: OpenRouter live pricing snapshot 2026-12-11 (473 models), cached at /home/you/.cache/hookbrake-bench/openrouter-models-2026-12-11.json
```

Cost prints `unknown` with a reason, and `cost_usd` is `null`, in exactly two cases: the model is not in the
snapshot, or `--base-url` is not OpenRouter (no price source is known for another endpoint). It never prints a
confident `0.00` for a model it could not price. A free model legitimately costs `$0.0000`.

Measured, `meta/muse-ember-1.1:free` on OpenRouter, one run per arm, 2026-12-12, on ci8, dep7, flask-wtf and gtf
(jsbf not yet included; it needs Node and was not run in that batch):

- **wall time:** 6-55 s per arm. Per task, both arms: ci8 13 s, dep7 45 s, flask-wtf 64 s, gtf 13 s. Four tasks took
  about 2.5 minutes of model time (132.9 s of arm time, 134.9 s including fixture setup and checks).
- **cost:** `$0.0000`, because a free model genuinely costs nothing. The paid equivalent of the same token counts,
  modelled at Gemini 3.6 Flash list prices ($0.75 per million input, $3.75 per million output), is $0.1653 for the
  bare arm and $0.1313 for the hookbrake arm. That number is **modelled**, not a bill.

A slower or paid model will move the wall time; the token counts are the part that stays comparable.

## How to read the output

```
task          bare tok  hook tok   ratio   bare s   hook s  passed
ci8               41203     35611   0.864    142.0    131.5  True/True
```

- `bare tok` / `hook tok`: prompt + completion tokens the provider billed for that arm.
- `ratio`: hook over bare. Below 1.000 means the hookbrake arm used fewer tokens.
- `cost`: from the price table, or `unknown` when the model is not listed.
- `passed`: the fixture's own check before the run failed and after it passed, per arm. If the bare arm passed
  and the hookbrake arm did not, the ratio is not a saving at any price.
- Each arm runs in its own temp directory, with a name that says nothing about the task or the arm, and the project
  inside it is always called `proj`. A pair is marked **VOID** rather than scored when either arm's transcript names
  the other arm's root: an agent that reads the other arm's files, or copies its solution, would otherwise score as a
  pass. `benchmarks/test_arm_isolation.py` pins both rules.
- A single run per arm is a data point, not a result. For anything you intend to publish, run each pair several
  times (`--arm both` repeatedly) and compare medians; the published numbers used 3-10 pairs per task.

## The tasks

Each fixture is a self-contained project under `benchmarks/tasks/<name>/` with a `task.json`. `check.py` and
`task.json` are not copied into the project the model works in: a check can hold the expected answer.

Small-output fixtures, where nothing reaches HookBrake's 10,000-character digest floor. They measure the
guard's own per-turn overhead, not compaction:

| fixture | what the agent has to do | check |
| :--- | :--- | :--- |
| `ci8` | read a CI log, fix two bugs in a pricing module | `python -m unittest discover -s tests -t . -q` |
| `dep7` | fix callers after a dependency upgrade removed a keyword argument | `python -m unittest discover -s tests -t . -q` |
| `gtf` | find the commit that introduced a regression in a 40-commit history | `python check.py` |
| `jsbf` | fix a Node build with two unresolved imports | `npm run build` |
| `flask-wtf` | fix a form-validation comparison bug | `python -m unittest discover -s tests -t . -q` |

Big-output fixtures, built so the output a model naturally asks for crosses the floor on the `run_shell` path.
The sizes are measured, raw and after HookBrake:

| fixture | what the agent has to do | natural command | raw -> digest |
| :--- | :--- | :--- | ---: |
| `suite-verbose` | 150 tests, 50 failing from one discount bug | `make test` (pytest -v) | 40,221 -> 14,552 chars |
| `history-dig` | find the commit that added a filter, in a 32-commit history with an 80-function refactor | `git log -p --follow -- ledger.py` | 17,340 -> 2,433 chars |
| `report-scan` | find three refund rows booked as sales in a 1,500-row report | `python report.py` | 61,660 -> 2,454 chars |
| `retry-charge` | fix a double charge after a provider timeout, from a log and two failing tests | `pytest -q`, `cat`, `grep`, `sed` | every output 0.07-3.8 KB, none reaches the floor |

`retry-charge` is the small-output control with real work in it: many moderate outputs, no single command over
the floor, so its ratio is the guard's cost with nothing compacted. `gtf` is the other control, five turns and
no exploration.

## NO-CROSSING: a pair that never reached the floor is not a measurement

A pair where nothing crossed the 10,000-character floor says nothing about compaction and does not enter the
ratio table, exactly as a pair whose arms saw each other does not. Those rows carry `no_crossing` and the
summary prints NO-CROSSING instead of a ratio. The same applies to a run that hit `--max-turns` (TRUNC): a
truncated trajectory is not a measurement. `crossed_floor` is computed from the pre-compaction size in the
wrapper's marker, so a hook arm that saw a 2 KB digest still counts as having crossed.

Every fixture is checked twice by the harness: it must fail its own check before the run (otherwise the fixture
is broken and the harness stops) and pass after a correct fix. `ci.log`, `upgrade.log`, `build.log` and
`test.log` are the recorded outputs the task hands the agent, so the run reproduces a large-output situation
without needing a specific CI provider.

## What it does not tell you

- **It reproduces the method, not our published figures.** The table in `docs/measured-results.md` is Codex on
  five specific tasks at recorded dates; this harness runs whatever model and endpoint you give it, so your
  numbers will differ from ours and that is expected. A critic should not have to discover that.
- One run per arm, by default, on one model. Sample size and model choice dominate the result; see the limits
  in [docs/measured-results.md](../docs/measured-results.md).
- Costs are list-price equivalents computed from a price table, not bills from a provider.
- The agent loop here is deliberately small (four tools, a turn budget). A real agent harness has more context,
  more retries and its own compaction, so absolute numbers will differ; the paired difference is what it shows.
