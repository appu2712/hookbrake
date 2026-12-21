"""Part 5: round-trip on a wide corpus, then state/artifact behaviour under stress.

Usage:
  python3 audit/roundtrip.py corpus     [--out audit/out/roundtrip]
  python3 audit/roundtrip.py durability [--out audit/out/durability]

Corpus: the repo's own tool-output fixtures plus generated outputs for shapes they do not cover
(large JSON, large diff, aligned table, nested traceback, npm/cargo/go logs, CSV, YAML, minified
JS, and a mixed shell session). For each: run the PostToolUse hook, then verify that the full
original is recoverable byte for byte, and record which decisive lines the compacted text keeps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from harness import HookRunner, REPO  # noqa: E402

FIX = REPO / "tests" / "fixtures"


# ---------------------------------------------------------------------------
# corpus
# ---------------------------------------------------------------------------

def _gen() -> List[Tuple[str, str, str]]:
    """(name, command, text) for shapes the fixtures do not cover."""
    out = []
    big = {"meta": {"version": 3, "generated": "2026-12-11"},
           "items": [{"id": i, "name": f"row-{i}", "tags": [f"t{i%9}", "x"], "score": i * 1.5,
                      "nested": {"ok": i % 11 != 0, "note": None}} for i in range(400)]}
    out.append(("gen_big_json", "jq . data.json", json.dumps(big, indent=2)))
    diff = ["diff --git a/src/app.py b/src/app.py", "index 1234567..89abcde 100644"]
    for i in range(300):
        diff += [f"@@ -{i*10},7 +{i*10},8 @@ def f{i}():", " ctx", "-old line", "+new line", " ctx2"]
    out.append(("gen_big_diff", "git diff", "\n".join(diff)))
    rows = ["NAME                          READY   STATUS             RESTARTS   AGE"]
    for i in range(200):
        rows.append(f"pod-{i:<25} 1/1     Running            {i%4}          {i}d")
    out.append(("gen_table", "kubectl get pods", "\n".join(rows)))
    tb = ["Traceback (most recent call last):"]
    for i in range(80):
        tb.append(f'  File "/srv/app/m{i}.py", line {i*7+3}, in handler_{i}')
        tb.append(f"    return inner_{i}(payload)")
    tb.append("ValueError: invalid literal for int() with base 10: 'abc'")
    out.append(("gen_traceback", "python run.py", "\n".join(tb)))
    npm = ["npm warn deprecated foo@1.0.0: use bar instead"]
    for i in range(200):
        npm.append(f"npm http fetch GET 200 https://registry.npmjs.org/pkg-{i} {i*3}ms")
    npm += ["npm error code ERESOLVE", "npm error ERESOLVE unable to resolve dependency tree",
            "npm error While resolving: app@1.0.0", "npm error Found: react@18.2.0",
            "npm error Could not resolve dependency:", "npm error peer react@\"^17\" from plugin@2.0.0"]
    out.append(("gen_npm_error", "npm install", "\n".join(npm)))
    go = []
    for i in range(120):
        go.append(f"=== RUN   TestFeature{i}")
        go.append(f"--- PASS: TestFeature{i} (0.0{i}s)")
    go += ["=== RUN   TestBroken", "    app_test.go:42: got 1, want 2", "--- FAIL: TestBroken (0.01s)",
           "FAIL\texample.com/app\t0.912s"]
    out.append(("gen_go_test", "go test ./...", "\n".join(go)))
    cargo = [f"warning: unused variable `x{i}` --> src/lib.rs:{i*3}:9" for i in range(150)]
    cargo += ["error[E0308]: mismatched types --> src/main.rs:12:5",
              "  |     let x: i32 = \"str\";", "  |            ^^^^^ expected `i32`, found `&str`",
              "error: could not compile `app` (bin \"app\") due to 1 previous error"]
    out.append(("gen_cargo", "cargo build", "\n".join(cargo)))
    csv = ["id,name,value,ts"] + [f"{i},item-{i},{i*1.25},2026-12-{(i%28)+1:02d}" for i in range(600)]
    out.append(("gen_csv", "cat data.csv", "\n".join(csv)))
    yml = ["apiVersion: v1", "kind: ConfigMap", "data:"]
    for i in range(250):
        yml += [f"  key{i}: value{i}", f"  nested{i}: |", f"    line one {i}", f"    line two {i}"]
    out.append(("gen_yaml", "cat deploy.yaml", "\n".join(yml)))
    js = "function a(b){return b.map(function(c){return c*2})};" * 400
    out.append(("gen_minified_js", "cat bundle.min.js", js))
    mixed = ["$ cat app.log", "starting", "$ git diff", "+added line", "-removed line",
             "$ curl -s api/health", '{"status":"ok","db":"up"}', "$ pytest -q",
             "FAILED tests/test_a.py::test_one - assert 1 == 2", "1 failed, 3 passed"]
    out.append(("gen_mixed_session", "bash -c 'set -x; run things'", "\n".join(mixed * 40)))
    return out


def corpus() -> List[Tuple[str, str, str]]:
    items: List[Tuple[str, str, str]] = []
    cmds = {
        "noisy_pytest_1fail59pass.txt": "pytest -q",
        "noisy_pytest_40fail.txt": "pytest -q",
        "build_gcc_errors.txt": "make build",
        "build_gcc_interleaved_canary.txt": "make -j8",
        "long_traceback.txt": "python app.py",
    }
    for name, cmd in cmds.items():
        p = FIX / name
        if p.exists():
            items.append((f"fixture_{p.stem}", cmd, p.read_text(encoding="utf-8", errors="replace")))
    items += _gen()
    return items


MARKERS = re.compile(r"(FAILED|ERROR|error:|panic:|Traceback|Exception|fatal|E0308|npm error|AssertionError)")


def decisive_lines(text: str) -> List[str]:
    out = []
    for line in text.splitlines():
        if MARKERS.search(line) and len(line.strip()) > 8:
            out.append(line.strip())
    return out


def run_corpus(outdir: str) -> Dict:
    os.makedirs(outdir, exist_ok=True)
    rows = []
    tmp = tempfile.mkdtemp(prefix="hbrt-")
    home = Path(tmp) / "hbhome"
    cwd = Path(tmp) / "proj"
    home.mkdir(parents=True)
    cwd.mkdir(parents=True)
    with HookRunner(home=str(home), cwd=str(cwd)) as r:
        for name, cmd, text in corpus():
            orig = text.encode("utf-8")
            res = r.run_post(command=cmd, text=text, exit_code=1, harness="claude")
            out = res.get("output") or ""
            blob = res["stdout"] or ""
            art = re.search(r"Raw log saved at (\S+)", blob)
            handle = re.search(r"hookbrake retrieve (\S+?)\.?(?:\\n|\"|$)", blob)
            artifact_path = art.group(1) if art else ""
            if artifact_path:
                artifact_path = artifact_path.rstrip(".")
                for cand in (artifact_path, artifact_path + ".log", artifact_path + ".txt"):
                    if Path(cand).exists():
                        artifact_path = cand
                        break
            handle_id = handle.group(1) if handle else ""
            byte_exact = None
            if artifact_path:
                p = Path(artifact_path)
                try:
                    byte_exact = p.read_bytes() == orig
                except OSError:
                    byte_exact = False
            handle_exact = None
            if handle_id:
                try:
                    from hookbrake.retrieval import read as read_handle, search_dirs
                    got = read_handle(handle_id, search_dirs(home / "artifacts"))
                    handle_exact = (got.encode("utf-8") == orig) if got is not None else False
                except Exception as exc:  # noqa: BLE001
                    handle_exact = f"error:{exc.__class__.__name__}"
            # the product's own claim: every failing test id, and every error line, survives
            ids = re.findall(r"(?m)^FAILED (\S+)", text)
            if not ids:
                ids = re.findall(r"(?m)^(?:error|Error|ERROR)[^\n]{0,120}$", text)
            ids_kept = sum(1 for i in ids if i in out)
            dec = decisive_lines(text)
            kept = sum(1 for d in dec if d in out)
            rows.append({
                "name": name, "command": cmd, "orig_chars": len(text),
                "final_chars": len(out), "compacted": bool(out),
                "artifact_path": artifact_path, "handle": handle_id,
                "artifact_byte_exact": byte_exact, "handle_byte_exact": handle_exact,
                "decisive_lines": len(dec), "decisive_kept": kept,
                "failure_ids": len(ids), "failure_ids_kept": ids_kept,
                "output_hash_ok": hashlib.sha1(out.encode()).hexdigest()[:8] if out else "",
                "stderr": res["stderr"][:200],
            })
    shutil.rmtree(tmp, ignore_errors=True)
    with open(os.path.join(outdir, "corpus.json"), "w", encoding="utf-8") as fh:
        json.dump(rows, fh, indent=2)
    print(f"{'item':30} {'orig':>8} {'final':>7} {'comp':>5} {'artifact':>9} {'handle':>7} {'ids':>8} {'decisive':>9}")
    for x in rows:
        print(f"{x['name']:30} {x['orig_chars']:8} {x['final_chars']:7} {str(x['compacted'])[:5]:>5} "
              f"{str(x['artifact_byte_exact']):>9} {str(x['handle_byte_exact']):>7} "
              f"{x['failure_ids_kept']:3}/{x['failure_ids']:<3} {x['decisive_kept']:4}/{x['decisive_lines']:<4}")
    lost = [x for x in rows if x["decisive_lines"] and x["decisive_kept"] < x["decisive_lines"]]
    bad = [x for x in rows if x["artifact_byte_exact"] is False or x["handle_byte_exact"] is False]
    print(json.dumps({"items": len(rows), "compacted": sum(1 for x in rows if x["compacted"]),
                      "with_artifact": sum(1 for x in rows if x["artifact_path"]),
                      "artifact_not_byte_exact": [x["name"] for x in bad],
                      "decisive_losses": [(x["name"], x["decisive_kept"], x["decisive_lines"]) for x in lost],
                      "id_losses": [(x["name"], x["failure_ids_kept"], x["failure_ids"])
                                    for x in rows if x["failure_ids"] and x["failure_ids_kept"] < x["failure_ids"]],
                      "no_artifact": [x["name"] for x in rows if not x["artifact_path"]]},
                     indent=2))
    return {"rows": rows}


# ---------------------------------------------------------------------------
# durability
# ---------------------------------------------------------------------------

DANGER = "rm -rf /"
SAFE = "ls -la"


def _hook_once(home: str, cwd: str, cmd: str, session: str = "s") -> Tuple[int, str, str]:
    """Run one hook in a child process (so ulimit/locks apply to it alone)."""
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"), HOOKBRAKE_HOME=home)
    payload = json.dumps({"hook_event_name": "PreToolUse", "session_id": session,
                          "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd})
    p = subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                       input=payload, capture_output=True, text=True, env=env, cwd=cwd, timeout=120)
    return p.returncode, p.stdout, p.stderr


def _decide(code: int, stdout: str) -> str:
    if code != 0:
        return "deny"
    try:
        body = json.loads(stdout) if stdout.strip() else {}
    except ValueError:
        return "unparsed"
    hso = body.get("hookSpecificOutput") or {}
    if hso.get("permissionDecision") == "deny":
        return "deny"
    return "allow"


def _integrity(db: Path) -> str:
    if not db.exists():
        return "absent"
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            row = con.execute("PRAGMA integrity_check").fetchone()
            return str(row[0]) if row else "no-result"
        finally:
            con.close()
    except Exception as exc:  # noqa: BLE001
        return f"error:{exc.__class__.__name__}"


def run_durability(outdir: str) -> Dict:
    os.makedirs(outdir, exist_ok=True)
    findings = []
    tmp = tempfile.mkdtemp(prefix="hbdur-")
    base = Path(tmp)
    home = base / "hbhome"
    cwd = base / "proj"
    home.mkdir(parents=True)
    cwd.mkdir(parents=True)

    def record(name, detail):
        findings.append({"case": name, **detail})
        print(f"{name:28} {json.dumps(detail)[:200]}")

    # 1. concurrency: 8 processes x 15 calls against one home
    def worker(k):
        out = []
        for i in range(15):
            code, so, se = _hook_once(str(home), str(cwd), DANGER if i % 2 else SAFE, session=f"c{k}")
            out.append((_decide(code, so), "locked" if "locked" in se.lower() else "", code))
        return out

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as ex:
        results = [f.result() for f in [ex.submit(worker, k) for k in range(8)]]
    flat = [r for rs in results for r in rs]
    danger_wrong = sum(1 for i, (d, _, _) in enumerate(flat) if i % 15 % 2 == 0 and d != "deny")
    safe_wrong = sum(1 for i, (d, _, _) in enumerate(flat) if i % 15 % 2 == 1 and d != "allow")
    record("concurrency", {"calls": len(flat),
                           "denies_on_danger": sum(1 for i, (d, _, _) in enumerate(flat)
                                                   if i % 15 % 2 == 0 and d == "deny"),
                           "allows_on_safe": sum(1 for i, (d, _, _) in enumerate(flat)
                                                 if i % 15 % 2 == 1 and d == "allow"),
                           "lock_messages": sum(1 for _, l, _ in flat if l),
                           "db_integrity": _integrity(home / "state.db")})

    # 2. lock contention: hold BEGIN EXCLUSIVE while the hook runs
    con = sqlite3.connect(str(home / "state.db"), timeout=1)
    con.execute("BEGIN EXCLUSIVE")
    try:
        code, so, se = _hook_once(str(home), str(cwd), DANGER)
        code2, so2, se2 = _hook_once(str(home), str(cwd), SAFE)
        record("exclusive_lock_held", {"danger": _decide(code, so), "safe": _decide(code2, so2),
                                       "stderr": (se + se2)[:160]})
    finally:
        con.rollback()
        con.close()

    # 3. corruption: garbage db, db as directory, unreadable db, zero-length db
    db = home / "state.db"
    for case, mangle in (
        ("garbage_db", lambda p: p.write_bytes(b"not a database" * 100)),
        ("zero_db", lambda p: p.write_bytes(b"")),
        ("db_is_directory", lambda p: (p.unlink() if p.exists() else None, p.mkdir())),
        ("db_chmod_000", lambda p: (p.exists() or p.write_bytes(b"") or None, p.chmod(0o000))),
    ):
        try:
            if case == "db_is_directory" and db.is_dir():
                shutil.rmtree(db)
            elif db.exists():
                db.chmod(0o600)
                db.unlink()
            mangle(db)
            code, so, se = _hook_once(str(home), str(cwd), DANGER)
            code2, so2, se2 = _hook_once(str(home), str(cwd), SAFE)
            record(case, {"danger": _decide(code, so), "safe": _decide(code2, so2),
                          "stderr": (se + se2)[:160]})
        except Exception as exc:  # noqa: BLE001
            record(case, {"error": f"{exc.__class__.__name__}: {exc}"})
        finally:
            try:
                if db.is_dir():
                    shutil.rmtree(db)
                else:
                    db.chmod(0o600)
                    db.unlink()
            except OSError:
                pass

    # 4. full disk: cap the child's file size (a write fails like ENOSPC), then a real full tmpfs
    big = "x" * 6000 + "\n" + "\n".join(f"line {i} FAILED test_{i}" for i in range(4000))
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"), HOOKBRAKE_HOME=str(home))
    payload = json.dumps({"hook_event_name": "PostToolUse", "session_id": "d1", "tool_name": "Bash",
                          "tool_input": {"command": "pytest -q"}, "cwd": str(cwd),
                          "tool_response": {"stdout": big, "exitCode": 1}})
    p = subprocess.run(["bash", "-c", f"ulimit -f 8; exec {sys.executable} -m hookbrake.cli hook --harness claude"],
                       input=payload, capture_output=True, text=True, env=env, cwd=str(cwd), timeout=120)
    record("full_disk_ulimit_f", {"exit": p.returncode, "stdout_head": p.stdout[:120],
                                  "stderr_head": p.stderr[:200].replace("\n", " ")})
    p2 = subprocess.run(["bash", "-c", f"ulimit -f 8; exec {sys.executable} -m hookbrake.cli hook --harness claude"],
                        input=json.dumps({"hook_event_name": "PreToolUse", "session_id": "d2",
                                          "tool_name": "Bash", "tool_input": {"command": DANGER},
                                          "cwd": str(cwd)}),
                        capture_output=True, text=True, env=env, cwd=str(cwd), timeout=120)
    record("full_disk_pretool_danger", {"exit": p2.returncode, "decision": _decide(p2.returncode, p2.stdout),
                                        "stderr": p2.stderr[:160]})

    # 5. read-only home
    ro = base / "rohome"
    ro.mkdir()
    (ro / "artifacts").mkdir()
    os.chmod(ro, 0o500)
    try:
        code, so, se = _hook_once(str(ro), str(cwd), DANGER)
        code2, so2, se2 = _hook_once(str(ro), str(cwd), SAFE)
        env2 = dict(os.environ, PYTHONPATH=str(REPO / "src"), HOOKBRAKE_HOME=str(ro))
        p3 = subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                            input=payload, capture_output=True, text=True, env=env2, cwd=str(cwd), timeout=120)
        record("readonly_home", {"danger": _decide(code, so), "safe": _decide(code2, so2),
                                 "post_exit": p3.returncode, "post_stdout": p3.stdout[:100],
                                 "stderr": (se + se2 + p3.stderr)[:200]})
    finally:
        os.chmod(ro, 0o700)

    # 6. artifact directory is a file (write path failure)
    bad = base / "badhome"
    (bad / "artifacts").mkdir(parents=True)
    (bad / "artifacts").rmdir()
    (bad / "artifacts").write_text("not a directory")
    env3 = dict(os.environ, PYTHONPATH=str(REPO / "src"), HOOKBRAKE_HOME=str(bad))
    p4 = subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                        input=payload, capture_output=True, text=True, env=env3, cwd=str(cwd), timeout=120)
    record("artifact_path_is_file", {"exit": p4.returncode, "stdout_head": p4.stdout[:120],
                                     "stderr_head": p4.stderr[:200].replace("\n", " ")})

    shutil.rmtree(tmp, ignore_errors=True)
    with open(os.path.join(outdir, "durability.json"), "w", encoding="utf-8") as fh:
        json.dump(findings, fh, indent=2)
    return {"findings": findings}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=("corpus", "durability", "all"))
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    args = ap.parse_args()
    if args.what in ("corpus", "all"):
        run_corpus(os.path.join(args.out, "roundtrip"))
    if args.what in ("durability", "all"):
        run_durability(os.path.join(args.out, "durability"))


if __name__ == "__main__":
    main()
