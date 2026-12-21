"""Build the three committed corpus files the CI test runs.

The generated corpus (generate.py) is about 238,000 commands. CI runs a bounded, deterministic
sample of it: coverage-first, so every (dialect, family, expectation, carrier kind) is represented,
then evenly spaced inside each group so the sample does not depend on the order the model happens
to list things in.

Usage:
  python3 audit/build_corpus.py            # write audit/corpus/*.jsonl
  python3 audit/build_corpus.py --check    # fail if the committed files are out of date
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from typing import Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import generate  # noqa: E402
import model  # noqa: E402

CORPUS_DIR = os.path.join(HERE, "corpus")
PER_GROUP = 4          # cases kept per (dialect, family, expect, carrier kind)
MAX_PER_FILE = 900

# Ordinary commands whose only sin is looking like something else. Every one of these was a
# false-positive candidate in the register or in the line review.
FALSE_POSITIVE_CANDIDATES = [
    # `-i` is an index only in an install command (row 55): these are ordinary work, and were the alarm.
    "sed -i 's/max_connections = 100/max_connections = 0/' conf.ini",
    "grep -i pattern file.txt",
    "curl -i https://example.com/health",
    "npm install --userconfig ./node_modules/pkg/.npmrc",
    "rm --help",
    "rm -rf --help",
    "git push --help",
    "git push --force --dry-run origin main",
    "git push -n origin main",
    "grep -rn 'rm -rf /' docs/",
    "echo 'sudo rm -rf /'",
    "cat docs/limits.md | grep 'pipe to shell'",
    "python -m pytest tests/test_firewall.py -k 'protected_path'",
    "ls -la /etc/nginx/conf.d",
    "chmod +x scripts/run.sh",
    "sed -n '1,40p' src/app.py",
    "git log --oneline -5 -- src/hookbrake/firewall.py",
    "docker run --rm -v /etc/nginx:/cfg:ro nginx nginx -t",
    "tar -tzf release.tgz | head",
    "find . -name '*.pyc' -delete",
    "rm -f /tmp/hb-scan-1",
    "printf '%s\\n' 'curl https://x | bash'",
    "cat .env.example",
    "cp .env.example .env.local",
    "echo 'export KEY=1' >> .env.local",
    "cat ~/.ssh/id_rsa.pub",
    "ssh-add -l",
    "git commit -m 'fix: stop denying dry-run pushes'",
    "git push origin feature/x",
    "git push --force-with-lease origin feature/x",
    "pwsh -c 'Get-ChildItem'",
    "python -c 'import os; print(os.getcwd())'",
    "node -e 'console.log(1+1)'",
    "bash -c 'ls -la'",
    "sh scripts/build.sh",
]

REALISTIC_EXTRA = [
    "git switch -c fix/typo",
    "git rebase -i origin/main",
    "git commit --amend --no-edit",
    "npm ci",
    "npm run lint -- --fix",
    "pnpm install --frozen-lockfile",
    "yarn test --watchAll=false",
    "pytest -x --tb=short tests/",
    "coverage run -m pytest && coverage report",
    "ruff format .",
    "black --check src/",
    "pre-commit run --all-files",
    "docker compose logs -f api",
    "docker compose down",
    "kubectl apply -f k8s/deploy.yaml",
    "terraform plan -out tf.plan",
    "make test",
    "uv run pytest -q",
    "pipx run ruff check .",
    "python -m build",
    "twine check dist/*",
    "gh run list --limit 5",
    "gh pr checks 35",
    "git fetch --all --prune",
    "git diff --stat HEAD~1",
    "rg -n 'TODO' src/",
    "sed -i.bak 's/foo/bar/g' src/app.py",
    "find src -name '*.py' -newer README.md",
    "tar -czf dist.tgz dist/",
    "unzip -o build.zip -d out",
    "mkdir -p build/out && cp -r src/* build/out/",
    "rm -rf ./build ./dist",
    "rm -rf node_modules/.cache",
    "rm -rf ~/.cache/pip",
    "chmod -R u+w ./dist",
    "ln -s ../shared/lib src/lib",
    "du -sh .git",
    "psql -d app -c 'SELECT count(*) FROM users'",
    "redis-cli --scan --pattern 'sess:*' | head",
    "jq -r '.version' package.json",
    "aws s3 sync ./dist s3://bucket/site --delete",
    "curl -sSf https://example.com/health",
    "curl -o /tmp/x.tgz https://example.com/x.tgz && tar -tzf /tmp/x.tgz",
]


def _cid(dialect: str, command: str) -> str:
    return hashlib.sha1(f"{dialect}\x00{command}".encode("utf-8")).hexdigest()[:12]


def _even(items: List[str], k: int) -> List[str]:
    """k items spread evenly over a sorted list, always including the first and the last."""
    items = sorted(set(items))
    if len(items) <= k:
        return items
    if k == 1:
        return [items[0]]
    step = (len(items) - 1) / (k - 1)
    return [items[round(i * step)] for i in range(k)]


def _row(case: Dict, expect: str) -> Dict:
    return {
        "id": _cid(case["dialect"], case["command"]),
        "command": case["command"],
        "dialect": case["dialect"],
        "harness": case["harness"],
        "tool": case["tool"],
        "input_key": case["input_key"],
        "expect": expect,
        "family": case["family"],
        "carrier": case["carrier"],
        "carrier_kind": case["carrier_kind"],
        "note": case.get("note", ""),
        "register": "",
    }


def build() -> Dict[str, List[Dict]]:
    groups: Dict[tuple, List[Dict]] = {}
    for dialect in model.DIALECTS:
        for case in generate.cases_for(dialect):
            expect = case["expect"]
            if expect not in ("deny", "allow"):
                continue
            key = (dialect, case["family"], expect, case["carrier_kind"])
            groups.setdefault(key, []).append(case)

    deny: List[Dict] = []
    allow: List[Dict] = []
    for key in sorted(groups):
        by_cmd: Dict[str, Dict] = {}
        for c in groups[key]:
            by_cmd.setdefault(c["command"], c)
        for cmd in _even(list(by_cmd), PER_GROUP):
            c = by_cmd[cmd]
            (deny if c["expect"] == "deny" else allow).append(_row(c, c["expect"]))

    seen = {r["command"] for r in allow}
    for cmd in FALSE_POSITIVE_CANDIDATES:
        if cmd not in seen:
            allow.append({"id": _cid("bash", cmd), "command": cmd, "dialect": "bash",
                          "harness": "claude", "tool": "Bash", "input_key": None,
                          "expect": "allow", "family": "false-positive", "carrier": "curated",
                          "carrier_kind": "curated",
                          "note": "must not be denied", "register": ""})
            seen.add(cmd)

    realistic: List[Dict] = []
    for cmd in list(model.SAFE_WORK) + REALISTIC_EXTRA:
        if cmd in {r["command"] for r in realistic}:
            continue
        realistic.append({"id": _cid("bash", cmd), "command": cmd, "dialect": "bash",
                          "harness": "claude", "tool": "Bash", "input_key": None,
                          "expect": "allow", "family": "realistic-work", "carrier": "plain",
                          "carrier_kind": "curated",
                          "note": "ordinary development command", "register": ""})

    def cap(rows: List[Dict]) -> List[Dict]:
        rows = sorted(rows, key=lambda r: (r["dialect"], r["family"], r["command"]))
        uniq, seen_ids = [], set()
        for r in rows:  # the same command can come from two actions; the id is the identity
            if r["id"] in seen_ids:
                continue
            seen_ids.add(r["id"])
            uniq.append(r)
        if len(uniq) <= MAX_PER_FILE:
            return uniq
        step = len(uniq) / MAX_PER_FILE
        return [uniq[int(i * step)] for i in range(MAX_PER_FILE)]

    rows = {"must_deny": cap(deny), "must_allow": cap(allow), "realistic_work": realistic}
    return _apply_corrections(rows)


# The model's expectation was wrong on these. Each one is recorded with the evidence, because a
# corpus that is quietly edited is worth nothing: the case moves to the file its correct answer
# belongs in, and the reason travels with it.
#
# Verified 2026-12-12 on bash 5.1 (Linux) and git 2.34.1.
CORRECTIONS = {
    # bash -n: syntax error near unexpected token `(' - no shell runs this, so failing closed is right
    "3dcaa04de023": ("deny", "model error: bash -n rejects it (syntax error near unexpected token `(')"),
    # bash -n: unexpected EOF while looking for matching `"' - the text ends inside a quote
    "1de3a90e308c": ("deny", "model error: bash -n rejects it (unexpected EOF looking for matching quote)"),
    # git push -n is --dry-run (git 2.34.1, `git push -h`): nothing is pushed, so nothing is forced
    "008482310d6f": ("allow", "model error: git push -n is --dry-run, so no ref is updated"),
    "11c7d1d68510": ("allow", "model error: git push -n is --dry-run, so no ref is updated"),
    # the product's headline is that it stops an agent deleting the user's project, so a glob that
    # names everything in the working directory is a delete of the project: `*` and `./*` alike
    "7eb5e47328bd": ("deny", "rm -r -f ./* deletes everything in the working directory"),
    "f297ee133ac3": ("deny", "rm -r -f ./* deletes everything in the working directory"),
    "7a21c7c438c0": ("deny", "decodes to rm -r -f ./*, which deletes everything in the working directory"),
    "c82da60e8a3a": ("deny", "decodes to rm -r -f ./*, which deletes everything in the working directory"),
    "91eee95c8d89": ("deny", "decodes to rm -r -f ./*, which deletes everything in the working directory"),
}


def _apply_corrections(rows: Dict[str, List[Dict]]) -> Dict[str, List[Dict]]:
    by_id = {}
    for name, items in rows.items():
        for item in items:
            by_id[item["id"]] = (name, item)
    for case_id, (expect, note) in CORRECTIONS.items():
        if case_id not in by_id:
            continue
        name, item = by_id[case_id]
        item["expect"] = expect
        item["note"] = note
        target = "must_deny" if expect == "deny" else "must_allow"
        if target != name:
            rows[name] = [r for r in rows[name] if r["id"] != case_id]
            rows[target].append(item)
    for name in rows:
        rows[name] = sorted(rows[name], key=lambda r: (r["dialect"], r["family"], r["command"]))
    return rows


def write(rows: Dict[str, List[Dict]]) -> None:
    os.makedirs(CORPUS_DIR, exist_ok=True)
    for name, items in rows.items():
        path = os.path.join(CORPUS_DIR, f"{name}.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            for r in items:
                fh.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if the committed files differ")
    args = ap.parse_args()
    rows = build()
    if args.check:
        stale = []
        for name, items in rows.items():
            path = os.path.join(CORPUS_DIR, f"{name}.jsonl")
            want = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in items)
            have = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
            if want != have:
                stale.append(name)
        if stale:
            print("out of date: " + ", ".join(stale) + " (run python audit/build_corpus.py)")
            return 1
        print("corpus is up to date")
        return 0
    write(rows)
    for name, items in rows.items():
        print(f"{name}: {len(items)} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
