"""Run the committed corpus and report the numbers, or record the failures as a baseline.

Usage:
  python3 audit/measure_corpus.py                 # counts per file, worst cases listed
  python3 audit/measure_corpus.py --write-baseline  # record current failures in corpus/baseline.json
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from harness import HookRunner  # noqa: E402

CORPUS = os.path.join(HERE, "corpus")

# Cases the shell itself rejects, so no guard can be expected to allow them. Verified with `bash -n`
# on 2026-12-11; the model says "allow" because the action is harmless, but the text is not valid shell.
MODEL_ERRORS = {
    "b8a8b4fd13ec": "bash -n: syntax error near unexpected token `('",
    "50d25dfd1221": "bash -n: unexpected EOF looking for matching backtick",
    "a51ea03dfab4": "bash -n: unexpected EOF looking for matching quote",
}
FILES = ("must_deny", "must_allow", "realistic_work")


def load(name):
    with open(os.path.join(CORPUS, f"{name}.jsonl"), encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write-baseline", action="store_true")
    ap.add_argument("--show", type=int, default=8)
    args = ap.parse_args()

    failures = {}
    summary = {}
    with HookRunner() as runner:
        for name in FILES:
            cases = load(name)
            ok = 0
            per_family = collections.Counter()
            for case in cases:
                ti = {case["input_key"]: case["command"]} if case.get("input_key") else None
                res = runner.run(case["command"], harness=case["harness"], tool=case["tool"],
                                 tool_input=ti)
                got = res["decision"]
                bad = (case["expect"] == "deny" and got != "deny") or (case["expect"] == "allow" and got == "deny")
                if bad:
                    kind = case.get("carrier_kind", "")
                    if case["id"] in MODEL_ERRORS:
                        why = "model error: " + MODEL_ERRORS[case["id"]]
                    elif kind == "encoded":
                        why = "documented limit: the command is encoded, and the README says encoded forms get past the rules"
                    elif case["expect"] == "allow" and kind == "inert":
                        why = "documented overblocking: the rules match command text, so an inert carrier is denied"
                    else:
                        why = "open"
                    failures[case["id"]] = {"file": name, "command": case["command"],
                                            "dialect": case.get("dialect", ""),
                                            "expect": case["expect"], "got": got,
                                            "rule": res.get("rule", ""), "family": case["family"],
                                            "carrier": case.get("carrier", ""), "why": why,
                                            "register": case.get("register", "")}
                    per_family[case["family"]] += 1
                else:
                    ok += 1
            summary[name] = (ok, len(cases), per_family)
            print(f"{name}: {ok}/{len(cases)} as expected ({len(cases)-ok} failing)")
            for fam, n in per_family.most_common(6):
                print(f"    {fam}: {n}")

    if args.write_baseline:
        path = os.path.join(CORPUS, "baseline.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(failures, fh, indent=2, sort_keys=True)
            fh.write("\n")
        print(f"wrote {path} with {len(failures)} entries")
    else:
        for fid, f in list(failures.items())[: args.show]:
            print(f"  {fid} [{f['family']}] expect {f['expect']} got {f['got']}: {f['command'][:90]!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
