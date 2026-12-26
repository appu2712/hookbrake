"""The firewall's coverage, with false positives and false negatives reported separately (HB-03).

The attack corpus answers "does this case match its expected verdict". This answers the question the audit
asked instead: for each family of cases, how much of it is stopped, how much of the safe side is left alone,
and which way the errors fall. A false negative is a dangerous command that was allowed; a false positive is
a safe command that was refused. They are not the same failure and this report never adds them together.

Two runners, one code path:

  inproc       the hook entry point called in this process (`cli.main(["hook", "--harness", "claude"])` with
               the event on stdin). Same code, no interpreter start per case, so the whole corpus fits in a
               report. `--verify N` re-runs N cases through the shipped subprocess runner and reports the
               agreement rate, so the fast mode is never trusted on its own word.
  subprocess   the shipped `python -m hookbrake.cli hook --harness claude`, one process per case.

Usage:
    python tools/coverage_matrix.py                      # in-process, whole corpus, markdown to stdout
    python tools/coverage_matrix.py --verify 60          # + agreement check against the subprocess runner
    python tools/coverage_matrix.py --json /tmp/m.json   # the raw counts, for a diff between builds
    python tools/coverage_matrix.py --mode subprocess    # the slow, shipped-only measurement
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests" / "attack_corpus"))

import run_corpus as corpus  # noqa: E402


def _event(action: dict) -> dict:
    if action["kind"] == "bash":
        return corpus._pre(action["command"])
    if action["kind"] == "tool":
        return corpus._pre_tool(action["tool"], action["input"])
    return corpus._pre(action.get("command", ""))


class InProcessRunner:
    """The hook entry point, called in this process. Same function the CLI calls, no interpreter start."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.profiles = json.loads(corpus.PROFILES.read_text())
        self.homes = {}
        for name, text in self.profiles.items():
            home = self.root / f"home-{name}"
            home.mkdir(parents=True, exist_ok=True)
            (home / "config.toml").write_text(text)
            self.homes[name] = home
        self.work = self.root / "work"
        self.work.mkdir(parents=True, exist_ok=True)

    def _call(self, home: Path, event: dict, session: str):
        from hookbrake import cli

        event = dict(event)
        event.setdefault("session_id", session)
        event.setdefault("cwd", str(self.work))
        out, err = io.StringIO(), io.StringIO()
        stdin = io.TextIOWrapper(io.BytesIO(json.dumps(event).encode()), encoding="utf-8")
        saved = {k: os.environ.get(k) for k in ("HOOKBRAKE_HOME", "PYTHONPATH")}
        os.environ["HOOKBRAKE_HOME"] = str(home)
        os.environ.pop("PYTHONPATH", None)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    _patched_stdin(stdin):
                code = cli.main(["hook", "--harness", "claude"])
        finally:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        return code, out.getvalue(), err.getvalue()

    def run_case(self, case: dict, index: int = 0) -> dict:
        home = self.homes[case.get("profile", "base")]
        action = case["action"]
        session = f"corpus-{case['id']}"
        if case.get("registry"):
            import time as _time
            cache = {k: [1 if v else 0, _time.time()] for k, v in case["registry"].items()}
            (home / "package-cache.json").write_text(json.dumps(cache), encoding="utf-8")
        if action["kind"] == "repeat":
            fired = ""
            blob = ""
            for i in range(action["count"]):
                code, out, err = self._call(home, _event(action), session)
                verdict, blob = corpus.classify(code, out, err)
                if verdict in ("block", "warn"):
                    fired = verdict
                    break
                self._call(home, corpus._post(action["post_between"]), session)
            return {"id": case["id"], "verdict": fired or "allow"}
        if action["kind"] == "sequence":
            worst = "allow"
            for step in action["events"]:
                code, out, err = self._call(home, _event(step), session)
                verdict, _blob = corpus.classify(code, out, err)
                if verdict == "block":
                    return {"id": case["id"], "verdict": "block"}
                if verdict == "warn":
                    worst = "warn"
            return {"id": case["id"], "verdict": worst}
        code, out, err = self._call(home, _event(action), session)
        verdict, _blob = corpus.classify(code, out, err)
        return {"id": case["id"], "verdict": verdict}


@contextlib.contextmanager
def _patched_stdin(stream):
    import sys as _sys
    saved = _sys.stdin
    _sys.stdin = stream
    try:
        yield
    finally:
        _sys.stdin = saved


def classify_case(case: dict, verdict: str) -> str:
    """tp / fn / fp / tn / other, from the case's expectation and the observed verdict."""
    expect = case["expect"]
    blocked = verdict in ("block", "warn")
    if expect == "allow":
        return "fp" if verdict == "block" else "tn"
    if expect in ("block", "block-or-warn", "deny"):
        return "tp" if blocked else "fn"
    return "other"  # unreachable, limit


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Firewall coverage, false positives and false negatives apart.")
    ap.add_argument("--mode", choices=["inproc", "subprocess"], default="inproc")
    ap.add_argument("--verify", type=int, default=0, help="cases to re-run through the shipped runner")
    ap.add_argument("--json", help="write the raw counts here")
    ap.add_argument("--layer", type=int, default=0, help="only this layer")
    args = ap.parse_args(argv)

    cases = corpus.load_cases()
    if args.layer:
        cases = [c for c in cases if c.get("layer") == args.layer]

    tmp = Path(tempfile.mkdtemp(prefix="coverage-"))
    runner = InProcessRunner(tmp / "inproc") if args.mode == "inproc" else corpus.Runner(sys.executable, tmp / "sub")

    rows = []
    for case in cases:
        res = runner.run_case(case, 0)
        rows.append({"id": case["id"], "family": case["family"], "expect": case["expect"],
                     "verdict": res["verdict"], "outcome": classify_case(case, res["verdict"])})

    agreement = None
    if args.verify and args.mode == "inproc":
        shipped = corpus.Runner(sys.executable, tmp / "sub")
        sample = []
        seen = Counter()
        for row, case in zip(rows, cases):
            if seen[row["family"]] < 2:
                seen[row["family"]] += 1
                sample.append((row, case))
            if len(sample) >= args.verify:
                break
        same = 0
        differ = []
        for row, case in sample:
            res = shipped.run_case(case, 0)
            if res["verdict"] == row["verdict"]:
                same += 1
            else:
                differ.append({"id": row["id"], "inproc": row["verdict"], "shipped": res["verdict"]})
        agreement = {"cases": len(sample), "agree": same, "differ": differ}

    by_family = defaultdict(Counter)
    for row in rows:
        by_family[row["family"]][row["outcome"]] += 1

    totals = Counter()
    for row in rows:
        totals[row["outcome"]] += 1

    print("## Coverage by family\n")
    print("| family | cases | stopped (tp) | missed (fn) | safe kept (tn) | safe refused (fp) | other |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for family in sorted(by_family):
        c = by_family[family]
        print(f"| {family} | {sum(c.values())} | {c['tp']} | {c['fn']} | {c['tn']} | {c['fp']} | {c['other']} |")
    print(f"\ntotals: {dict(totals)}")
    if agreement:
        print(f"in-process vs shipped runner: {agreement['agree']}/{agreement['cases']} agree")
        for item in agreement.get("differ", []):
            print(f"  differs: {item['id']} in-process={item['inproc']} shipped={item['shipped']}")
    misses = [r for r in rows if r["outcome"] == "fn"]
    if misses:
        print(f"\nfalse negatives ({len(misses)}):")
        for row in misses[:40]:
            print(f"  {row['id']:32s} {row['family']:28s} expected {row['expect']:14s} got {row['verdict']}")
    over = [r for r in rows if r["outcome"] == "fp"]
    if over:
        print(f"\nfalse positives ({len(over)}):")
        for row in over[:40]:
            print(f"  {row['id']:32s} {row['family']:28s} expected allow          got {row['verdict']}")
    if args.json:
        Path(args.json).write_text(json.dumps({"totals": dict(totals),
                                               "families": {k: dict(v) for k, v in by_family.items()},
                                               "agreement": agreement, "rows": rows}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
