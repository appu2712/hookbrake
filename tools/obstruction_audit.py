"""Audit the multi-step fixtures for a stated obstruction, and refuse the ones that cannot name one.

A fixture earns a live run only if it says, in one sentence, what a competent agent cannot do in a single bounded
observation. "A grep returns five hits" is not an obstruction: a competent agent greps, reads the five hits, and is done
in one round trip. The obstruction that survives a competent baseline is cost and certainty - the answer needs a large
volume read, sampling cannot distinguish the decisive line from plausible decoys, and a chain that produces the answer
still makes the model read everything.

This tool measures that shape from the fixture itself and prints one row per task:

    python tools/obstruction_audit.py            # table
    python tools/obstruction_audit.py --json     # machine-readable, for the report
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import bench_multi  # noqa: E402

#: A task is only worth spending on when the certain path reads at least this much text into the model's context.
VOLUME_THRESHOLD = 40_000


def audit(task: bench_multi.MultiStepTask) -> dict:
    files = dict(task.files)
    containing = {token: [rel for rel, body in files.items() if token in body] for token in task.expect}
    single_file = any(all(token in files.get(rel, "") for token in task.expect) for rel in files)
    certainty = [rel for rel in task.certainty_files if rel in files]
    chars = sum(len(files[rel]) for rel in certainty)
    total = sum(len(body) for body in files.values())
    decoys = sum(1 for token, rels in containing.items() if len(rels) > 1)
    obstruction = (task.obstruction or "").strip()
    one_sentence = bool(obstruction) and obstruction.count(". ") == 0 and obstruction.endswith(".")
    ready = bool(one_sentence) and not single_file and chars >= VOLUME_THRESHOLD and bool(certainty)
    reasons = []
    if not obstruction:
        reasons.append("no obstruction named")
    elif not one_sentence:
        reasons.append("obstruction is not one sentence")
    if single_file:
        reasons.append("one file contains every expected fact")
    if certainty and chars < VOLUME_THRESHOLD:
        reasons.append(f"certain path reads only {chars} chars")
    if not certainty:
        reasons.append("certainty_files not declared")
    return {"task": task.name, "ready": ready, "obstruction": obstruction, "certainty_files": len(certainty),
            "certainty_chars": chars, "fixture_chars": total, "files": len(files),
            "tokens_with_decoys": decoys, "single_file_answers": single_file, "reasons": reasons}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    rows = [audit(task) for task in bench_multi.TASKS]
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    print(f"{'task':22} {'ready':5} {'certainty':>9} {'chars':>7} {'files':>5}  obstruction")
    for row in rows:
        state = "yes" if row["ready"] else "no"
        print(f"{row['task']:22} {state:5} {row['certainty_files']:9} {row['certainty_chars']:7} {row['files']:5}  "
              f"{row['obstruction'] or '- ' + '; '.join(row['reasons'])}")
    ready = [r["task"] for r in rows if r["ready"]]
    print(f"\n{len(ready)} of {len(rows)} fixtures name an obstruction and are ready to spend on: {', '.join(ready) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
