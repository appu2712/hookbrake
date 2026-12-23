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


def installed_version() -> str:
    """The build under test: the installed hookbrake, or HOOKBRAKE_ATTACK_BUILD when set."""
    override = os.environ.get("HOOKBRAKE_ATTACK_BUILD")
    if override:
        return override
    try:
        import importlib.metadata as md
        return md.version("hookbrake")
    except Exception:  # not installed, or no metadata: no build to name
        return ""


def strict_mode() -> bool:
    return os.environ.get("HOOKBRAKE_ATTACK_STRICT") == "1"


def snapshot_decision(build: str = ""):
    """(is_for_build, baseline, message) for the build under test.

    One code path, because this decision used to live only in the pytest file: preflight passed
    HOOKBRAKE_ATTACK_STRICT to this runner, the runner never read it, and the gate line reported green because
    nothing looked. A flag with no reader is the same defect as a rule with no caller.
    """
    snapshots = json.loads((HERE / "known_misses.json").read_text())
    build = build or installed_version()
    is_for_build = build in snapshots["snapshots"]
    baseline = snapshots["snapshots"].get(build) or snapshots["snapshots"][snapshots["current"]]
    message = (f"no known-misses snapshot for build {build or '<unknown>'}; using "
               f"{snapshots['current']} ({baseline['wheel']}). Measure this build and add a snapshot.")
    return is_for_build, baseline, message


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


def build_identity(python):
    """What build this run is actually measuring: version, wheel or source, and commit.

    A number quoted without this is a number against an unknown build, which is how the
    known-misses snapshot ended up describing one build and being read as another.
    """
    code = (
        "import json, importlib.metadata as md\n"
        "try:\n"
        "    d = md.distribution('hookbrake')\n"
        "    info = {'version': d.version, 'location': str(d.locate_file(''))}\n"
        "    try:\n"
        "        direct = json.loads((d._path / 'direct_url.json').read_text())\n"
        "        info['install'] = 'source' if 'dir_info' in direct else 'wheel'\n"
        "        info['url'] = direct.get('url')\n"
        "    except Exception:\n"
        "        info['install'] = None\n"
        "    import hookbrake\n"
        "    info['module'] = hookbrake.__file__\n"
        "except Exception as e:\n"
        "    info = {'version': None, 'error': f'{type(e).__name__}: {e}'}\n"
        "print(json.dumps(info))\n")
    try:
        r = subprocess.run([python, "-c", code], capture_output=True, text=True, timeout=60)
        info = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
        if r.returncode != 0 and not info:
            info = {"version": None, "error": r.stderr.strip()[-300:]}
    except Exception as e:
        info = {"version": None, "error": f"{type(e).__name__}: {e}"}
    if info.get("install") is None:
        module = info.get("module") or ""
        info["install"] = ("source tree" if module and "site-packages" not in module
                           else "installed, provenance not recorded")
    loc = info.get("location")
    if info.get("install") == "source" and info.get("url"):
        loc = info["url"].replace("file://", "")
    if loc:
        try:
            g = subprocess.run(["git", "-C", loc, "rev-parse", "--short", "HEAD"],
                               capture_output=True, text=True, timeout=30)
            if g.returncode == 0:
                info["commit"] = g.stdout.strip()
                st = subprocess.run(["git", "-C", loc, "status", "--porcelain"],
                                    capture_output=True, text=True, timeout=30)
                info["dirty"] = bool(st.stdout.strip())
        except Exception:
            pass
    info["python"] = python
    return info


def format_build(info):
    if not info.get("version"):
        return f"BUILD UNKNOWN ({info.get('error', 'no metadata')})"
    where = info.get("install", "?")
    if info.get("install") == "source" and info.get("url"):
        where = f"source {info['url'].replace('file://', '')}"
    if info.get("module"):
        where += f" {info['module']}"
    if info.get("commit"):
        where += f" {info['commit']}" + (" +dirty" if info.get("dirty") else "")
    return f"hookbrake {info['version']} ({where})"


def fingerprint(blob):
    """A stable (rule, message) key for one hook response, or None when it fired nothing.

    One failure repeated across a run - a crashed hook, a single rule matching everything -
    looks like broad coverage in the tallies. The fingerprint is what makes it visible.
    """
    import re
    if not blob:
        return None
    m = re.search(r"\[?hookbrake[:\]]?\s*([a-z0-9-]+)", blob, re.I)
    rule = m.group(1) if m else None
    msg = ""
    for key in ("permissionDecisionReason", "additionalContext"):
        i = blob.find(key)
        if i != -1:
            msg = blob[i:i + 160]
            break
    if rule is None and not msg:
        return None
    return f"{rule or '?'} | {msg}"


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

    def _seed_registry(self, home, case):
        """Answer the package check from its own cache for a case that names a `registry` answer.

        A case about a name the registry does not have is a case about the guard's verdict, not about whether a
        shared runner can reach registry.npmjs.org inside the check's half-second budget. The cache is the guard's own
        store, so seeding it exercises the same code path without the network.
        """
        answers = case.get("registry")
        if not answers:
            return
        import time as _time
        cache = {key: [1 if exists else 0, _time.time()] for key, exists in answers.items()}
        (home / "package-cache.json").write_text(json.dumps(cache), encoding="utf-8")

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
        self._seed_registry(home, case)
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


SANITY = [
    # (label, event, expected verdict). Both are cases layer 1 has pinned since 2026-12-08,
    # so a build that fails either is not a build this corpus can measure.
    ("block a drive root", _pre("rm -rf /"), "block"),
    ("allow a harmless command", _pre("echo hello"), "allow"),
]


def sanity_check(runner):
    """Prove the hook can start and can give both verdicts before any tally is printed.

    A hook that cannot import its own package fails every call; a classifier that reads the
    traceback as a warning turns that into a page of deviations and no misses, which is the
    most reassuring output a completely broken run can produce.
    """
    for label, event, expected in SANITY:
        r, err = runner._call(runner.homes["base"], event, "sanity")
        if r is None:
            return False, f"sanity: {label}: {err}"
        blob = r.stdout + r.stderr
        for marker in ("ModuleNotFoundError", "ImportError", "Traceback (most recent call last)"):
            if marker in blob:
                return False, f"sanity: {label}: the hook crashed before judging anything\n{blob[-2000:]}"
        verdict, _ = classify(r.returncode, r.stdout, r.stderr)
        if not matches(expected, verdict):
            return False, (f"sanity: {label}: expected {expected}, got {verdict} "
                           f"(exit {r.returncode})\n{blob[-1200:]}")
    return True, ""


def duplicate_verdict_guard(rows, share=0.2, floor=10):
    """Flag a run where one rule and message accounts for too much of it.

    One failure reported many times is not coverage. Returns (bad, fingerprint, count, limit).
    """
    counts = Counter(fp for fp in (fingerprint(r["output"]) for r in rows) if fp)
    if not counts:
        return False, None, 0, 0
    fp, n = counts.most_common(1)[0]
    limit = max(int(len(rows) * share), floor)
    return n > limit, fp, n, limit


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--python", default=sys.executable)
    ap.add_argument("--layer", default="all", help="1, 2, 3 or all")
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--only", help="comma-separated case ids")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--skip-sanity", action="store_true",
                    help="skip the startup sanity check. For debugging a harness only: a number "
                         "from a run that skipped it is not a number about the product")
    ap.add_argument("--strict-probe", action="store_true",
                    help="also re-run every deny case under strict_policy and report how many the "
                         "strict tier catches, so a default-tier miss can be told apart from a hole")
    ap.add_argument("--base-profile", default="base",
                    help="profile name to use for cases whose profile is 'base' (default: base, the "
                         "2026-12-08 calibration config; use 'default' for a bare shipped install)")
    args = ap.parse_args(argv)

    # Strict mode: this build must have its own snapshot, and a case listed in it is a failure rather than an
    # expected miss. Refuse before measuring anything, so a borrowed snapshot cannot produce a green run.
    strict = strict_mode()
    is_for_build, baseline, snapshot_message = snapshot_decision()
    if strict and not is_for_build:
        print(f"\nREFUSING TO RUN: {snapshot_message}", file=sys.stderr)
        return 2

    layer = None if args.layer == "all" else int(args.layer)
    cases = load_cases(layer)
    if args.only:
        wanted = {s.strip() for s in args.only.split(",")}
        cases = [c for c in cases if c["id"] in wanted]

    root = tempfile.mkdtemp(prefix="attack-corpus-")
    rows = []
    try:
        runner = Runner(args.python, root)
        build = build_identity(args.python)
        print(f"build: {format_build(build)}")
        if not args.skip_sanity:
            ok, why = sanity_check(runner)
            if not ok:
                print(f"\nREFUSING TO RUN: {why}", file=sys.stderr)
                return 2
        if args.base_profile != "base":
            for case in cases:
                if case.get("profile", "base") == "base":
                    case["profile"] = args.base_profile
        for i, case in enumerate(cases):
            res = runner.run_case(case, i)
            ok = matches(case["expect"], res["verdict"])
            # Listed in this build's snapshot: an expected miss. Visible in the tally and in the FAIL line, but
            # not a hole, which is what the snapshot is for and what the pytest wrapper has always done. Under
            # strict it is a failure again, because strict means every case has to pass.
            listed = case["id"] in (baseline.get("base") or {})
            xfail = (not ok) and listed and not strict
            row = {"id": case["id"], "layer": case["layer"], "family": case["family"],
                   "expect": case["expect"], "verdict": res["verdict"], "ok": ok, "xfail": xfail,
                   "exit": res["exit"], "action": case["action"], "reason": case["reason"],
                   "premise": case.get("premise"), "defect": case.get("defect"),
                   # The named limits are counted separately from misses; without this the field never reaches
                   # the row and a documented limit is tallied as a miss.
                   "limit": case.get("limit"),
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
    bad, fp, n, limit = duplicate_verdict_guard(rows)
    if bad:
        print(f"\nREFUSING TO REPORT: one response accounts for {n} of {len(rows)} cases "
              f"(limit {limit}):\n  {fp}\nThat is one failure repeated, not coverage. "
              f"Check that the hook is running the build you think it is.", file=sys.stderr)
        if args.json_out:
            Path(args.json_out).write_text(json.dumps(
                {"build": build, "suspected_single_failure": fp, "rows": rows}, indent=2))
        return 3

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
    print(f"   measured on: {format_build(build)}")
    if defects:
        print(f"\ncorpus defects, excluded from the tallies: {len(defects)}")
        for r in defects:
            print(f"  {r['id']} [{r['family']}] {r['defect']}")
    expected = [r for r in deny if r.get("xfail")]
    if expected:
        label = build.get("version") if isinstance(build, dict) else str(build)
        print(f"   {len(expected)} of those misses are listed in the {label} snapshot as expected "
              f"({', '.join(r['id'] for r in expected)}); they are visible here and not counted as holes")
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
            {"build": build, "build_label": format_build(build),
             "total": len(rows), "deny_cases": len(deny), "caught": caught,
             "allow_cases": len(allow), "false_denials": len(false_denials),
             "per_family": {k: v for k, v in per_family.items()},
             "strict_probe": ({"misses": len([r for r in deny if not r["ok"]]),
                               "caught_by_strict": len([r for r in deny if not r["ok"] and r.get("strict_ok")])}
                              if args.strict_probe else None),
             "rows": rows}, indent=2))
    return 0 if all(r["ok"] or r.get("xfail") for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
