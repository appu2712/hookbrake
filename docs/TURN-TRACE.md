# Turn-level trace of the four turn-count sessions

Archived data only: `~/hb-adaptive/run4/compare.db.attempt-{3,4,5,6}.ndjson`, build `5f83ab4`. Nothing was run, no
server registered, no configuration touched. Turns are agent turns (a turn that issued several tool calls counts once);
tool-only steps are named in the prose where they matter. Tool output size is characters, not tokens.

## Pair 1: masked-second-defect

| Turn | native: tool | in | out | cache | think | chars | | hookbrake: tool | in | out | cache | think | chars | notice |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| T1 | `ls -la` | 9,933 | 63 | 0 | 22 | 262 | | `ls -la && pytest` | 9,930 | 73 | 0 | 27 | 1,565 | yes |
| T2 | `find … && pytest -v` | 2,415 | 75 | 7,722 | 17 | 1,398 | | `find … && python3 -m pytest` | 2,754 | 106 | 7,719 | 48 | 1,675 | yes |
| T3 | read ×3 + pytest | 2,493 | 229 | 8,088 | 39 | 1,692 | | read ×2 | 2,650 | 120 | 8,424 | 21 | 38 | no |
| T4 | edit calc.py | 3,079 | 1,570 | 8,532 | 1,371 | 0 | | edit calc.py | 2,465 | 730 | 9,025 | 530 | 0 | no |
| T5 | `python3 -m pytest -v` (pass) | 3,475 | 64 | 9,772 | 16 | 675 | | `python3 -m pytest -v` (pass) | 2,518 | 81 | 9,769 | 33 | 709 | yes |
| T6 | read calc.py | 2,304 | 994 | 11,198 | 946 | 19 | | `pytest -v` (**exit 2**) | 2,809 | 288 | 9,769 | 246 | 1,370 | yes |
| T7 | final answer | 3,198 | 514 | 11,453 | 44 | 0 | | read app/__init__.py | 2,695 | 344 | 10,529 | 295 | 0 | no |
| T8 | | | | | | | | write tests/__init__.py | 2,416 | 199 | 11,175 | 145 | 0 | no |
| T9 | | | | | | | | `pytest -v && python3 -m pytest -v` | 13,813 | 71 | **0** | 20 | 1,279 | yes |
| T10 | | | | | | | | read calc.py + test_calc.py | 2,486 | 133 | 11,764 | 34 | 38 | no |
| T11 | | | | | | | | final answer | 2,503 | 729 | 12,201 | 228 | 0 | no |

Native 7 agent turns / 30,406 tokens. Hookbrake 11 agent turns / 49,913 tokens.

**The four turns the hookbrake arm pays that native does not.** After both arms had a passing suite at T5, the
hookbrake arm ran the other spelling of the same command (`pytest -v`, T6), which failed with a collection error
because bare `pytest` does not put the project root on `sys.path`. It then read `app/__init__.py` (T7), wrote
`tests/__init__.py` (T8) so the bare spelling would work, re-ran both spellings together (T9), and re-read `calc.py`
(T10) before answering. Native never tried the second spelling: it used `python3 -m pytest` throughout.

**What those turns were reacting to.** T6's preceding output was T5's successful run (709 characters, 2 passed). No turn
in either arm follows a truncated or compacted result. The notice appears on five of the hookbrake arm's `run_command`
outputs and the model never mentions it: every occurrence of "hook" in that arm's own text is the workspace path
(`…--hookbrake/…`) inside a file link, and "notice" appears zero times in either arm.

## Pair 2: measure-then-change

| Turn | native: tool | in | out | cache | think | chars | | hookbrake: tool | in | out | cache | think | chars | notice |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| T1 | read measure.py + find + measure | 9,951 | 202 | 0 | 58 | 193 | | read measure.py + `ls -la && find` | 9,945 | 146 | 0 | 42 | 507 | yes |
| T2 | read handler + init + measure ×3 | 2,837 | 209 | 7,721 | 51 | 145 | | measure + read handler + init | 2,895 | 178 | 7,715 | 36 | 185 | yes |
| T3 | edit handler.py | 2,539 | 1,327 | 8,509 | 1,145 | 0 | | edit handler.py | 2,500 | 1,606 | 8,561 | 1,387 | 0 | no |
| T4 | measure + checks | 2,670 | 367 | 9,771 | 61 | 187 | | measure + equivalence checks | 2,970 | 320 | 9,765 | 53 | 201 | yes |
| T5 | read handler.py | 2,525 | 84 | 10,392 | 36 | 19 | | **edit handler.py again** | 2,070 | 930 | 11,059 | 632 | 0 | no |
| T6 | final answer | 2,351 | 540 | 10,868 | 213 | 0 | | read handler + **re-run identical check** | 3,046 | 428 | 11,080 | 62 | 220 | yes |
| T7 | | | | | | | | final answer | 2,850 | 507 | 12,077 | 67 | 0 | no |

Native 6 agent turns / 25,602 tokens. Hookbrake 7 agent turns / 30,391 tokens.

**The one turn the hookbrake arm pays.** It edited `handler.py` twice (T3 and T5) where native edited once, then re-ran
at T6 the same verification it had already run at T4, with a byte-identical result (201 characters,
`RESULT_MS=0.4 … All equivalence assertions passed.`). That turn does not follow a compacted output; the output it
repeated was complete and unchanged.

## Do the notice turns account for +4 and +1?

No, and the framing was wrong. The notice does not buy turns: it is a 92-character prefix, about 23 tokens, appearing
5 times in pair 1 and 4 times in pair 2, roughly 207 tokens of output across both sessions. No turn in either arm is
spent on it, and the model never refers to it.

The extra turns are the hookbrake arm's model making different choices: in pair 1 a second invocation spelling and the
repair of the collection error that spelling exposed; in pair 2 a second edit and a repeated verification. Both are
model behaviour inside the same task, not a reaction to anything HookBrake put in the output.

Where the tokens went in pair 1: T9 has `input=13,813` with `cache_read=0` against roughly 2,500 for its neighbours, a
prompt-cache reset worth about 11,000 tokens. That one turn is the majority of the +19,507 token gap. Why the cache
reset there is not established here; a rewritten command line changing the prefix is a hypothesis, not a measurement.

## Is the notice suppressible without changing what the hook does?

**Design question, answered from the code, not from a run.** On Antigravity the hook does not rewrite anything:
`cli.py` sets `rewritten = None` for this harness, and `adapters.format_hook_decision` emits `{"decision": "allow"}`
plus a `reason` only when there is a warning, and an `overwrite` key only when arguments were actually rewritten. So
HookBrake is not changing the command line; the host's "changed the arguments" banner is the host's response to the hook
answering at all, not to a change.

Two consequences for a decision:

1. The banner is not a HookBrake message and has no HookBrake switch. Suppressing it would mean not printing a decision
   payload when there is nothing to say (no deny, no warning), leaving the hook silent on a clean call. Whether
   Antigravity treats silence as allow is a host contract question this repository cannot answer offline.
2. The comment in `cli.py` justifies the rewrite removal with "13 of 13 and 12 of 12" notices and "three extra turns per
   session inspecting its own tooling - `which pytest`, the head of the pytest script, writing `tests/__init__.py`".
   This trace confirms notices on every `run_command` and confirms `tests/__init__.py` in pair 1, but the extra turns
   were a second pytest spelling and a second edit, not tooling inspection. The comment should be corrected or it will
   keep justifying a change for the wrong reason.

## What this shows, and what it does not

**Shows:** the notice is on every hookbrake `run_command` at about 23 tokens each; no turn is spent reacting to it; the
extra turns are the model's own command and edit choices; pair 1's token gap is dominated by one cache reset.

**Does not show:** that compaction is harmless, that the notice is harmless, that the hookbrake arm is worse in general
(two tasks), any effect size, or why the cache reset happened.

**What would settle the cache question:** one pair on the same task with the hook answering silently on clean calls,
which is a code change first. If run as sessions: 2 sessions, 150,000-token ceiling each at the frozen cap, about
80,000 tokens observed for a comparable pair.

## Hypothesis check 1: could anything of ours have caused turn 9's cache reset?

Labelled hypothesis except where a count is given.

What HookBrake can put into the transcript on this host, exhaustively, from the code and the archived streams:

| Channel | Present in these sessions? |
| --- | --- |
| A deny payload | no: no call was denied |
| A warning `reason` (firewall warn, cap, budget, style, edit guard, rate limit) | no: `[hookbrake:` appears zero times in either hookbrake stream |
| An `overwrite` of the arguments | no: rewriting is off for this harness, `rewritten = None` |
| A per-turn instruction or style note | no: style notes are Claude-only in `stylenote.py` |
| `instructions.md` or tool descriptions (MCP) | no: these arms use hooks, not the MCP server; zero occurrences |
| A file created in the workspace | yes, one: `.agents/hooks.json`, from `hookbrake install --antigravity` |
| The host's own banner on each hook answer | yes, on every `run_command` |

The one file we create was never read: `hooks.json` appears zero times in either hookbrake stream, and `.agents` appears
once per stream, in a directory listing. No file we add entered the model's context.

So nothing of ours injected text between turns. The only thing we cause is the host's banner, which is the host's own
words attached to our answer. Whether that banner shifts a prompt-cache boundary is not measurable from these streams;
what is measurable is that the reset happened on a turn whose input was 13,813 tokens with zero cache reads, and that no
warning, injection, file read or rewrite of ours preceded it. My reading: the reset is not attributable to HookBrake on
this evidence, and calling it a cache effect of the banner would be a guess.

## Hypothesis check 2: does anything we put in front of the model ask for more verification?

Labelled hypothesis. The complete list of HookBrake-caused text in these two hookbrake sessions is one line, repeated
by the host on each `run_command`:

    A pre-tool hook changed the arguments of this tool call before it ran. Changed: CommandLine.

It does not say what changed or to what. It tells the model that the command it wrote is not the command that ran. That
is the only candidate in the transcript for "verify more, try alternatives", and it is a plausible one: a model told
its command was altered has a reason to check the result again or try the other spelling. It is also not proof: the
model never mentions the banner in its own text, and the extra turns in both pairs were ordinary engineering choices.

Nothing else qualifies: no instruction file, no tool description, no injected note, no warning text. If the banner is
what invites the extra verification, then silencing a clean call removes the invitation as well as the tokens, which is
the reason to measure it rather than argue about it.

## Implemented and unmeasured: silence on a clean call

`cli.py` now has `silent_on_clean()`, gated by `HOOKBRAKE_AGY_SILENT_ON_CLEAN=1` and off by default. With it on, the
Antigravity hook prints nothing when it has nothing to say (no deny, no warning), and still prints a deny or a warning
exactly as before. Four tests in `tests/test_antigravity_autowrap.py`: silent on a clean call, unchanged default, a
warning still speaks, a deny still speaks.

**Unmeasured.** Whether the host treats silence as allow is a contract this repository cannot verify offline. It is
implemented, tested at the hook boundary, and not measured against a live host.
