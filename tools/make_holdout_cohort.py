"""Deterministic generator for the P11 fresh-holdout cohort (JSON tool payloads and table output).

    python tools/make_holdout_cohort.py [--check]

The cohort exists because the first P11 holdout was spent, and because its families (pytest logs, compiler output) are
the two families the existing mechanisms were built for. The preregistration for this cohort
(docs/audit/p11-holdout2-preregistration.md) fixes the files, and this script regenerates them byte for byte so the
cohort is reproducible rather than hand-edited.

`--check` regenerates into memory and compares with what is on disk; it changes nothing and exits non-zero on a
mismatch. The controller is never invoked here: the cohort is not run until the safety standard is settled.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "holdout2"

ISSUES = ["crash on empty input", "flaky retry after timeout", "wrong total in report", "memory grows on reload",
          "typo in help text", "slow query on large table", "lost update under load", "unicode mangled in export"]
USERS = ["dana", "ravi", "mei", "tomas", "priya", "sam", "nadia", "omar"]
LABELS = ["bug", "performance", "docs", "regression", "needs-repro"]
PATHS = ["src/app/handlers.py", "src/app/models.py", "src/lib/retry.py", "docs/usage.md", "tests/test_handlers.py"]
PACKAGES = ["left-pad-ish", "yaml-parser", "http-client", "date-utils", "csv-writer", "retry-lite", "tiny-router"]
SEVERITIES = ["low", "moderate", "high", "critical"]


def json_github_issues() -> str:
    """A pretty-printed list response, the shape a GitHub issues call returns."""
    rng = random.Random(20261215)
    items = []
    for i in range(120):
        items.append({
            "id": 1000 + i,
            "number": 400 + i,
            "title": rng.choice(ISSUES) + " (%d)" % i,
            "state": rng.choice(["open", "closed"]),
            "user": {"login": rng.choice(USERS), "id": 5000 + rng.randrange(100)},
            "labels": [{"name": rng.choice(LABELS)} for _ in range(rng.randrange(1, 4))],
            "assignee": None if rng.random() < 0.4 else {"login": rng.choice(USERS)},
            "comments": rng.randrange(0, 30),
            "created_at": "2026-%02d-%02dT%02d:%02d:%02dZ" % (rng.randrange(1, 13), rng.randrange(1, 28),
                                                              rng.randrange(0, 24), rng.randrange(0, 60),
                                                              rng.randrange(0, 60)),
            "body": ("Steps to reproduce:\\n1. run the tool\\n2. observe the failure\\n\\n"
                     "Expected: no failure. Actual: see traceback.\\n" + "detail line %d\\n" % i * 6),
            "files": [{"filename": rng.choice(PATHS), "additions": rng.randrange(1, 90),
                       "deletions": rng.randrange(0, 40)} for _ in range(rng.randrange(1, 4))],
        })
    return json.dumps(items, indent=2) + "\n"


def json_npm_audit() -> str:
    """An audit report: nested objects, long advisory strings, repeated shapes."""
    rng = random.Random(20261216)
    vulns = {}
    for i, pkg in enumerate(PACKAGES * 3):
        name = pkg if i < len(PACKAGES) else "%s-%d" % (pkg, i)
        vulns[name] = {
            "name": name,
            "severity": rng.choice(SEVERITIES),
            "isDirect": rng.random() < 0.5,
            "via": [{"source": 1000 + i, "name": name, "dependency": name,
                     "title": "Prototype pollution in %s" % name,
                     "url": "https://example.invalid/advisories/%d" % (1000 + i),
                     "severity": rng.choice(SEVERITIES),
                     "range": ">=1.0.0 <1.2.3",
                     "cwe": ["CWE-%d" % rng.randrange(20, 1000)],
                     "cvss": {"score": round(rng.uniform(3.0, 9.8), 1),
                              "vectorString": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}}],
            "effects": [],
            "range": ">=1.0.0 <1.2.3",
            "nodes": ["node_modules/%s" % name],
            "fixAvailable": {"name": name, "version": "1.2.4", "isSemVerMajor": rng.random() < 0.3},
        }
    return json.dumps({"auditReportVersion": 2,
                       "vulnerabilities": vulns,
                       "metadata": {"vulnerabilities": {s: rng.randrange(0, 9) for s in SEVERITIES},
                                    "dependencies": {"prod": 240, "dev": 810, "total": 1050},
                                    "devDependencies": 810, "optionalDependencies": 12,
                                    "totalDependencies": 1050}},
                      indent=2) + "\n"


def table_ps_aux() -> str:
    """A wide process table: hundreds of rows, one header, aligned columns."""
    rng = random.Random(20261217)
    users = ["root", "www-data", "postgres", "sandbox", "node"]
    cmds = ["/usr/sbin/nginx: worker process", "python3 -m gunicorn app:wsgi", "postgres: checkpointer",
            "node /app/server.js", "/usr/bin/redis-server 127.0.0.1:6379", "sshd: sandbox [priv]",
            "cron -f", "/usr/lib/systemd/systemd-journald", "java -Xmx2g -jar /app/api.jar"]
    lines = ["USER         PID %CPU %MEM    VSZ   RSS TTY      STAT START   TIME COMMAND"]
    for i in range(400):
        lines.append("%-10s %6d %4.1f %4.1f %7d %5d %-8s %-4s %5s %6s %s" % (
            rng.choice(users), 1000 + i * 3, rng.uniform(0.0, 42.0), rng.uniform(0.0, 18.0),
            rng.randrange(20000, 4000000), rng.randrange(2000, 900000), "?" if rng.random() < 0.5 else "pts/0",
            rng.choice(["Ss", "S", "Sl", "R+", "Ssl"]), "%02d:%02d" % (rng.randrange(0, 24), rng.randrange(0, 60)),
            "%d:%02d.%02d" % (rng.randrange(0, 9), rng.randrange(0, 60), rng.randrange(0, 100)),
            rng.choice(cmds)))
    return "\n".join(lines) + "\n"


def table_kubectl_pods() -> str:
    """A kubectl get pods -o wide table: long names, repeated statuses, one header."""
    rng = random.Random(20261218)
    apps = ["checkout", "catalog", "payments", "search", "identity", "notifications", "ledger"]
    statuses = ["Running", "Running", "Running", "CrashLoopBackOff", "Pending", "Completed", "Running"]
    lines = ["NAME                                     READY   STATUS             RESTARTS   AGE   IP            NODE"]
    for i in range(300):
        app = rng.choice(apps)
        name = "%s-%s-%s" % (app, "".join(rng.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(9)),
                             "".join(rng.choice("abcde") for _ in range(5)))
        lines.append("%-40s %-7s %-18s %-10s %-5s %-13s %s" % (
            name, rng.choice(["1/1", "2/2", "0/1"]), rng.choice(statuses), rng.randrange(0, 12),
            "%dh" % rng.randrange(1, 900), "10.%d.%d.%d" % (rng.randrange(0, 60), rng.randrange(0, 250),
                                                            rng.randrange(1, 250)),
            "ip-10-%d-%d-%d.ec2.internal" % (rng.randrange(0, 60), rng.randrange(0, 250), rng.randrange(1, 250))))
    return "\n".join(lines) + "\n"


FILES = {
    "json_github_issues.json": json_github_issues,
    "json_npm_audit.json": json_npm_audit,
    "table_ps_aux.txt": table_ps_aux,
    "table_kubectl_pods.txt": table_kubectl_pods,
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    bad = 0
    for name, fn in FILES.items():
        text = fn()
        path = OUT / name
        if args.check:
            on_disk = path.read_text(encoding="utf-8") if path.exists() else None
            state = "same" if on_disk == text else "DIFFERS"
            if on_disk != text:
                bad += 1
            print("%-26s %7d chars  %s" % (name, len(text), state))
        else:
            path.write_text(text, encoding="utf-8")
            print("%-26s %7d chars  written" % (name, len(text)))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
