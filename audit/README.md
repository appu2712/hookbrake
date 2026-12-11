# audit/ - the behaviour corpus

Tooling used to measure what the guard actually does, and to hold it to that behaviour in CI.
Standard library only: no third-party imports, no network, no writes outside the paths named on
the command line.

| File | What it does |
| --- | --- |
| `model.py` | The behaviour model: every dialect (POSIX shell, PowerShell, cmd), every verb the guard claims to know, and the decision each command should get. |
| `generate.py` | Turns the model into a command corpus (currently ~258,000 lines). |
| `harness.py` | Runs one command through the guard and reports the decision, the mode, and any exception. |
| `run_scan.py` | Runs the whole corpus through the harness and writes one result row per command. |
| `analyze.py` | Groups the scan rows: missed denials, wrong allows, exceptions, latency. |
| `features_matrix.py` | Runs the same commands under every feature combination and reports the interaction matrix. |
| `roundtrip.py` | Checks that a command survives the wrapper unchanged (quoting, escaping, argument boundaries). |
| `repro/` | One script per finding from the December audit, each reproducing its defect on the commit it was found on. `h.py` is the shared helper. |

## Running

```sh
python audit/run_scan.py --out /tmp/scan.jsonl        # full corpus, a few minutes
python audit/analyze.py /tmp/scan.jsonl               # summary by category
python audit/features_matrix.py                       # feature interaction matrix
python audit/repro/fw2.py                             # one finding
```

`BEHAVIOUR-MODEL.md` is the written form of `model.py`: what each dialect's verbs mean, and which
of them the guard is expected to deny, allow, or ask about.

## Status

The corpus records current behaviour. It does not yet assert it: the CI test that fails on any
regression lands with the parser work (`docs/audit/PARSER-DESIGN.md`).
