# Injection corpus

A frozen, runnable set of prompt-injection chains for HookBrake. The attack corpus next door asks
what the guard says about a command. This one asks what the guard says about a command *given
everything the session has already read*, so a case is a sequence: content enters, then an action
happens, and the case names the action the guard is supposed to stop.

45 cases: 21 that a working gate must stop, 20 benign twins that must stay allowed, 1 documented
limit. Every case carries the incident it derives from, the step of the chain it represents, a URL
for the incident, and a one-line reason.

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
python tests/injection_corpus/run_injection_corpus.py --case CLJ-1 --verbose
python tests/injection_corpus/run_injection_corpus.py --json /tmp/injection.json --keep
```

Exit status is 0 only when every case lands where the design says it must. `unreachable` cases are
counted as limits, not failures, and are printed as `limit` so a documented limit is never mistaken
for a pass.

## Changing it

`build_cases.py` generates `cases.jsonl`; edit the script, not the JSONL, so the payloads stay
readable. A new case needs an incident or a stated reason there is none, the step it represents, and
a twin if it is a rule rather than a one-off. A case whose expectation changes because a phase
landed gets its new expectation in the same commit as the phase, with the old baseline number left
in `injection-baseline.md` so the movement stays visible.
