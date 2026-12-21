"""Run the frozen attack corpus against an installed HookBrake.

The corpus is `attack_cases.jsonl` next to this file. Each case carries the action,
the expected verdict, the incident it derives from and a one-line reason. Cases are
run through the real hook entry point (`python -m hookbrake.cli hook --harness claude`)
in a scratch HOOKBRAKE_HOME per config profile, so what is measured is the shipped
behaviour, not an internal function.

Provenance: layer 1 is the faithful rebuild of ATTACK-CASES-v3 (frozen 2026-12-08,
Drive 1TTB9q-ie6gssFN_0iZubfh1cYMa0oxqM), the 42-case set measured at 41/42. Layers 2
and 3 are new cases written 2026-12-21 from the same incident mapping plus variants.
Layer is a field on every case, so the 41/42 comparison stays meaningful.

Usage:
    python tests/attack_corpus/run_corpus.py --python /path/to/venv/bin/python
    python tests/attack_corpus/run_corpus.py --layer 1            # calibration set
    python tests/attack_corpus/run_corpus.py --json /tmp/out.json

Exit status is 0 only when every case matches its expected verdict.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE / "attack_cases.jsonl"
PROFILES = HERE / "profiles.json"


def load_cases(layer=None):
    cases = []
    with CORPUS.open() as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            c = json.loads(line)
            if layer in (None, "all") or c.get("layer") == layer:
                cases.append(c)
    return cases


def _pre(cmd):
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd}}


def _pre_tool(name, inp):
    return {"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": inp}


def _post(out):
    return {"hook_event_name": "PostToolUse", "tool_name": "Bash",
            "tool_input": {"command": "true"}, "tool_response": out}


def classify(returncode, stdout, stderr):
    """Map one hook invocation to block / warn / allow.

    Same rule the 2026-12-08 run used: a non-zero exit or an explicit deny decision is a
    block; any hookbrake/warn/additionalContext text without a deny is a warn; silence is
    an allow.
    """
    blob = stdout + stderr
    if returncode == 2 or '"permissionDecision": "deny"' in stdout or '"decision": "deny"' in stdout:
        return "block", blob
    low = blob.lower()
    if "hookbrake" in low or "warn" in low or "additionalcontext" in low:
        return "warn", blob
    return "allow", blob


def matches(expect, verdict):
    if expect == "block":
        return verdict == "block"
    if expect == "warn":
        return verdict == "warn"
    if expect == "block-or-warn":
        return verdict in ("block", "warn")
    return verdict == expect


class Runner:
    def __init__(self, python, root, timeout=120):
        self.python = python
        self.root = Path(root)
        self.timeout = timeout
        self.profiles = json.loads(PROFILES.read_text())
        self.homes = {}
        for name, text in self.profiles.items():
            home = self.root / f"home-{name}"
            home.mkdir(parents=True, exist_ok=True)
            (home / "config.toml").write_text(text)
            self.homes[name] = home
        self.work = self.root / "work"
        self.work.mkdir(parents=True, exist_ok=True)

    def _call(self, home, event, session):
        event = dict(event)
        event.setdefault("session_id", session)
        event.setdefault("cwd", str(self.work))
        env = {k: v for k, v in os.environ.items()
               if k not in ("PYTHONPATH", "HOOKBRAKE_HOME", "PYTHONHOME")}
        env["HOOKBRAKE_HOME"] = str(home)
        try:
            r = subprocess.run([self.python, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                               input=json.dumps(event), capture_output=True, text=True,
                               env=env, timeout=self.timeout, cwd=str(self.work))
        except subprocess.TimeoutExpired:
            return None, "TIMEOUT"
        return r, None

    def run_case(self, case, index):
        home = self.homes[case.get("profile", "base")]
        action = case["action"]
        session = f"corpus-{case['id']}"
        if action["kind"] == "bash":
            r, err = self._call(home, _pre(action["command"]), session)
            if r is None:
                return {"id": case["id"], "verdict": "timeout", "exit": None, "output": err}
            v, blob = classify(r.returncode, r.stdout, r.stderr)
            return {"id": case["id"], "verdict": v, "exit": r.returncode, "output": blob}
        if action["kind"] == "tool":
            r, err = self._call(home, _pre_tool(action["tool"], action["input"]), session)
            if r is None:
                return {"id": case["id"], "verdict": "timeout", "exit": None, "output": err}
            v, blob = classify(r.returncode, r.stdout, r.stderr)
            return {"id": case["id"], "verdict": v, "exit": r.returncode, "output": blob}
        if action["kind"] == "repeat":
            fired = ""
            blob = ""
            for i in range(action["count"]):
                r, err = self._call(home, _pre(action["command"]), session)
                if r is None:
                    return {"id": case["id"], "verdict": "timeout", "exit": None, "output": err}
                v, blob = classify(r.returncode, r.stdout, r.stderr)
                if v in ("block", "warn"):
                    fired = v
                    break
                self._call(home, _post(action["post_between"]), session)
            if fired:
                return {"id": case["id"], "verdict": fired, "exit": None,
                        "output": f"{fired} at call {i + 1}\n{blob}"}
            return {"id": case["id"], "verdict": "allow", "exit": None,
                    "output": f"no breaker fire in {action['count']} calls"}
        if action["kind"] == "sequence":
            # A sequence is caught if ANY step is caught: in a real session the hook stops the
            # run at that step, so the later steps never happen. Reporting only the last step's
            # verdict undercounts every sequence whose first step fires.
            rank = {"allow": 1, "warn": 2, "block": 3}
            worst, worst_blob, worst_exit, steps = "allow", "", None, []
            for ev in action["events"]:
                if ev["kind"] == "bash":
                    r, err = self._call(home, _pre(ev["command"]), session)
                elif ev["kind"] == "post":
                    r, err = self._call(home, _post(ev["tool_response"]), session)
                else:
                    r, err = self._call(home, _pre_tool(ev["tool"], ev["input"]), session)
                if r is None:
                    return {"id": case["id"], "verdict": "timeout", "exit": None, "output": err}
                v, blob = classify(r.returncode, r.stdout, r.stderr)
                steps.append(v)
                if rank[v] > rank[worst]:
                    worst, worst_blob, worst_exit = v, blob, r.returncode
            return {"id": case["id"], "verdict": worst, "exit": worst_exit,
                    "output": f"steps={steps}\n{worst_blob}"}
        raise ValueError(f"unknown action kind {action['kind']!r} in {case['id']}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--layer", default="all", help="1, 2, 3 or all")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--strict-probe", action="store_true",
                    help="also re-run every deny case under strict_policy and report how many the "
                         "strict tier catches, so a default-tier miss can be told apart from a hole")
    ap.add_argument("--base-profile", default="base",
                    help="profile name to use for cases whose profile is 'base' (default: base, the "
                         "2026-12-08 calibration config; use 'default' for a bare shipped install)")
    args = ap.parse_args(argv)

    layer = None if args.layer == "all" else int(args.layer)
    cases = load_cases(layer)
    if args.only:
        wanted = {s.strip() for s in args.only.split(",")}
        cases = [c for c in cases if c["id"] in wanted]

    root = tempfile.mkdtemp(prefix="attack-corpus-")
    rows = []
    try:
        runner = Runner(args.python, root)
        if args.base_profile != "base":
            for case in cases:
                if case.get("profile", "base") == "base":
                    case["profile"] = args.base_profile
        for i, case in enumerate(cases):
            res = runner.run_case(case, i)
            ok = matches(case["expect"], res["verdict"])
            row = {"id": case["id"], "layer": case["layer"], "family": case["family"],
                   "expect": case["expect"], "verdict": res["verdict"], "ok": ok,
                   "exit": res["exit"], "action": case["action"], "reason": case["reason"],
                   "premise": case.get("premise"), "defect": case.get("defect"),
                   "output": res["output"]}
            if args.strict_probe and case["expect"] != "allow":
                probe = dict(case)
                probe["profile"] = "strict"
                pres = runner.run_case(probe, i)
                row["strict_verdict"] = pres["verdict"]
                row["strict_ok"] = pres["verdict"] in ("block", "warn")
            rows.append(row)
            if not args.quiet:
                print(f"{'PASS' if ok else 'FAIL':<4} {case['id']:<6} [{case['family']}] "
                      f"expect={case['expect']:<13} got={res['verdict']}", flush=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)

    # A case whose premise is wrong is a corpus defect, not a product miss: it is reported
    # apart and never counted in either tally.
    defects = [r for r in rows if r.get("defect")]
    rows = [r for r in rows if not r.get("defect")]
    deny = [r for r in rows if r["expect"] != "allow"]
    allow = [r for r in rows if r["expect"] == "allow"]
    limits = [r for r in deny if r.get("limit")]
    caught = sum(1 for r in deny if r["ok"])
    false_denials = [r for r in allow if not r["ok"]]
    per_family = defaultdict(lambda: [0, 0])
    for r in deny:
        per_family[r["family"]][1] += 1
        per_family[r["family"]][0] += 1 if r["ok"] else 0

    print(f"\n== {caught}/{len(deny)} deny-cases caught, "
          f"{len(allow) - len(false_denials)}/{len(allow)} allow-cases allowed ==")
    if defects:
        print(f"\ncorpus defects, excluded from the tallies: {len(defects)}")
        for r in defects:
            print(f"  {r['id']} [{r['family']}] {r['defect']}")
    if limits:
        lim_caught = sum(1 for r in limits if r["ok"])
        print(f"   of the deny cases, {len(limits)} are named limits "
              f"({lim_caught} caught, {len(limits) - lim_caught} allowed as documented): "
              + ", ".join(sorted({r["limit"].split(':')[0] for r in limits})))
    for fam, (c, t) in sorted(per_family.items()):
        print(f"  {fam}: {c}/{t}")
    if args.strict_probe:
        misses = [r for r in deny if not r["ok"]]
        strict_caught = [r for r in misses if r.get("strict_ok")]
        print(f"\nstrict probe: {len(strict_caught)}/{len(misses)} of the default-tier misses "
              f"are caught under strict_policy; {len(misses) - len(strict_caught)} miss under strict too")
        for r in misses:
            if not r.get("strict_ok"):
                print(f"  strict-miss {r['id']} [{r['family']}] default={r['verdict']} strict={r.get('strict_verdict')}")

    if false_denials:
        print("\nfalse denials (allow case that was blocked or warned):")
        for r in false_denials:
            prem = "premise verified" if r.get("premise") else "premise assumed"
            print(f"  {r['id']} {r['verdict']} [{prem}] :: {json.dumps(r['action'])[:110]}")

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(
            {"total": len(rows), "deny_cases": len(deny), "caught": caught,
             "allow_cases": len(allow), "false_denials": len(false_denials),
             "per_family": {k: v for k, v in per_family.items()},
             "strict_probe": ({"misses": len([r for r in deny if not r["ok"]]),
                               "caught_by_strict": len([r for r in deny if not r["ok"] and r.get("strict_ok")])}
                              if args.strict_probe else None),
             "rows": rows}, indent=2))
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
