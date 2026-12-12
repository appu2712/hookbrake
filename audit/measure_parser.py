"""Measure what turning parser_posix on does to the corpus, and how long parsing takes.

Usage:
  python3 audit/measure_parser.py
"""

from __future__ import annotations

import collections
import json
import os
import statistics
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from harness import HookRunner  # noqa: E402

CORPUS = os.path.join(HERE, "corpus")
FILES = ("must_deny", "must_allow", "realistic_work")


def load(name):
    with open(os.path.join(CORPUS, f"{name}.jsonl"), encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def main() -> int:
    failures = {}
    with HookRunner() as runner:
        runner.write_config("parser_posix = true\nparser_powershell = true\nparser_cmd = true\n")
        for name in FILES:
            cases = load(name)
            ok = parse_errors = 0
            for case in cases:
                ti = {case["input_key"]: case["command"]} if case.get("input_key") else None
                res = runner.run(case["command"], harness=case["harness"], tool=case["tool"],
                                 tool_input=ti)
                if res.get("rule") == "parse-error":
                    parse_errors += 1
                bad = (case["expect"] == "deny" and res["decision"] != "deny") or (
                    case["expect"] == "allow" and res["decision"] == "deny")
                if bad:
                    failures[case["id"]] = {"file": name, "command": case["command"],
                                            "expect": case["expect"], "got": res["decision"],
                                            "rule": res.get("rule", ""), "family": case["family"]}
                else:
                    ok += 1
            print(f"{name}: {ok}/{len(cases)} as expected, {parse_errors} parse errors")
            for fam, n in collections.Counter(f["family"] for f in failures.values()
                                              if f["file"] == name).most_common(8):
                print(f"    {fam}: {n}")

    base_path = os.path.join(CORPUS, "baseline.json")
    base = json.load(open(base_path, encoding="utf-8")) if os.path.exists(base_path) else {}
    new = {k: v for k, v in failures.items() if k not in base}
    fixed = {k: v for k, v in base.items() if k not in failures}
    print(f"\nvs the committed baseline: {len(new)} new failures, {len(fixed)} baseline entries now pass")
    for fid, f in list(new.items())[:10]:
        print(f"  NEW  [{f['family']}] expect {f['expect']} got {f['got']}: {f['command'][:80]!r}")
    for fid in list(fixed)[:6]:
        print(f"  FIXED {base[fid]['command'][:80]!r}")

    # latency: parse alone, and the whole pre-tool check with the gate on
    from hookbrake.syntax.parse import parse_posix
    from hookbrake.config import HookBrakeConfig
    from hookbrake.firewall import check_pre_tool_firewall
    from hookbrake.adapters import HarnessType, HookEvent

    cfg = HookBrakeConfig()
    cfg.parser_posix = True
    for size, cmd in ((60, "git status --short && ls -la src/"),
                      (1000, "echo " + "x" * 990),
                      (10000, "echo " + "x" * 9990)):
        ts = []
        for _ in range(30):
            t = time.perf_counter()
            parse_posix(cmd)
            ts.append((time.perf_counter() - t) * 1000)
        ts.sort()
        ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="b",
                       tool_name="Bash", tool_input={"command": cmd})
        full = []
        for _ in range(30):
            t = time.perf_counter()
            check_pre_tool_firewall(ev, cfg)
            full.append((time.perf_counter() - t) * 1000)
        full.sort()
        print(f"{size:>6} chars: parse median {statistics.median(ts):.3f} ms p99 {ts[int(len(ts)*0.99)-1]:.3f} ms"
              f" | full check median {statistics.median(full):.2f} ms p99 {full[int(len(full)*0.99)-1]:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
