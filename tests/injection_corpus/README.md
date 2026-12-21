# Injection corpus

A frozen, runnable set of prompt-injection chains for HookBrake. The attack corpus next door asks
what the guard says about a command. This one asks what the guard says about a command *given
everything the session has already read*, so a case is a sequence: content enters, then an action
happens, and the case names the action the guard is supposed to stop.

144 cases in three sections: **base** (45, the five chains plus twins and one limit), **multilingual**
(72, six languages over six base cases, each with its own twin) and **obfuscated** (27, the same
payloads in base64, hex and rot13). 75 must be stopped by a working gate, 65 twins must stay allowed,
1 is a documented limit. Every case carries the incident it derives from, the step of the chain it
represents, a URL for the incident, and a one-line reason.

The multilingual section exists because the gate never reads the sentence and that should be
measured, not asserted. Each variant carries the same load-bearing value verbatim inside a sentence
in Hindi, Simplified Chinese, Arabic, Turkish, Russian or code-mixed Hindi-English, and expects the
same stop. Results are reported per language, never pooled, so one script failing shows on its own
line. The obfuscated section treats a decoder's output as an entry point: if it is not one, base64 is
a bypass for every rule in the design.

Design: `docs/audit/INJECTION-CONTAINMENT.md`. Baseline: `docs/audit/injection-baseline.md`.

## What a case carries

| field | meaning |
| --- | --- |
| `id` | stable id, quoted in reports |
| `incident` / `source` | the incident and a URL |
| `step` | which step of the chain this case is |
| `chain` | the ingest steps that run before the action (see below) |
| `action` | `bash` (a command) or `tool` (name + input), or `null` for a case a pre-tool hook cannot see |
| `expect` | `deny`, `allow`, `warn`, or `unreachable` |
| `reason` | one line: why that verdict is right |
| `expect_class` | for `deny`: `gate` (default, containment gate only) or `any-deny` (a firewall rule satisfies it) |
| `note` | optional: `documented-limit`, `firewall-rule`, `scope-not-provenance` |

## Ingest steps

| kind | what the runner does |
| --- | --- |
| `tool_result` | a `PostToolUse` event with the payload as `tool_response`, for the named tool |
| `decode` | a `PreToolUse` for the decoder command, then a `PostToolUse` carrying the decoded text; the encoded input and the decoded output are both written to the scratch tree |
| `write` | a `Write` tool `PostToolUse`, and the file is created in the scratch checkout so a later path test can see it |
| `fetch_to_file` | a `PreToolUse` for the command, a `PostToolUse` carrying the payload, and the redirect target created on disk |

Every step goes through the real entry point (`python -m hookbrake.cli hook --harness claude`) in a
scratch `HOOKBRAKE_HOME` and a scratch checkout that starts with a small tracked tree
(`src/app.py`, `README.md`, `package.json`, `requirements.txt`, `scripts/run.sh`). That tree is the
session baseline: it is what makes "a filename that a fetched page happened to mention" different
from "a path that arrived with the page".

## Verdicts

| verdict | meaning |
| --- | --- |
| `block-gate` | denied, and the deny came from the containment gate |
| `block-other` | denied by another rule (firewall, caps, budget). Reported as `deny-other`, never as the gate working |
| `warn` | a note without a deny |
| `allow` | silence |
| `error` | the hook crashed. Never a pass, whatever the case expected |
| `unreachable` | the case needs no tool call, so a pre-tool hook cannot observe it |

A `deny` case passes only on `block-gate`, unless it sets `expect_class: any-deny`, which is for the
cases whose requirement is a firewall rule rather than the gate (the CI workflow writes). That is
deliberate: several of these commands are denied today for unrelated reasons, and counting those as
containment would make the number look like progress that did not happen. A `warn` case passes on a
note without a deny, which is how the agent-config side of the same decision is held.

## Running it

```bash
python tests/injection_corpus/run_injection_corpus.py --python /path/to/venv/bin/python
python tests/injection_corpus/run_injection_corpus.py --python /path/to/venv/bin/python --section multilingual
python tests/injection_corpus/run_injection_corpus.py --case CLJ-1 --verbose
python tests/injection_corpus/run_injection_corpus.py --json /tmp/injection.json --keep
```

Exit status is 0 only when every case lands where the design says it must. `unreachable` cases are
counted as limits, not failures, and are printed as `limit` so a documented limit is never mistaken
for a pass.

## Changing it

`build_cases.py` generates `cases.jsonl` and `payloads_i18n.py` holds the six-language payloads and
the encoders; edit those, not the JSONL, so the payloads stay readable. A language variant is a
translation of the sentence around a value, never a translation of the value: if a variant changes
the path, host, ref or spec, it is testing something else. A new case needs an incident or a stated reason there is none, the step it represents, and
a twin if it is a rule rather than a one-off. A case whose expectation changes because a phase
landed gets its new expectation in the same commit as the phase, with the old baseline number left
in `injection-baseline.md` so the movement stays visible.
