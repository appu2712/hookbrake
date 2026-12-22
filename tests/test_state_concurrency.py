"""Eight hook processes at once must not deny ordinary work and must not raise.

The audit found a plain `ls -la` denied in 5 of 24 runs when eight hook processes raced, with a
traceback, and a held lock stalling a hook for more than 40 seconds. This test reproduces the shape
of that load: eight processes, each running many hook calls through the real entry point against one
shared state directory, with `ls -la <n>` as the command (each call distinct, so the loop breaker
is not what is being tested here).

Acceptance (docs/audit/PARSER-DESIGN.md, section 12): zero denials, zero exceptions, and a
per-call wall time that stays inside the budget.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "src"
WORKERS = 8
CALLS = int(os.environ.get("HB_CONCURRENCY_CALLS", "200"))

WORKER = r'''
import json, os, sys
from types import SimpleNamespace
import io
from contextlib import redirect_stdout, redirect_stderr

sys.path.insert(0, {src!r})
from hookbrake import cli

outcomes = []
for i in range({calls}):
    payload = json.dumps({{"hook_event_name": "PreToolUse", "session_id": "s" + str(os.getpid()) + "-" + str(i),
                          "cwd": {cwd!r}, "tool_name": "Bash",
                          "tool_input": {{"command": "ls -la " + str(i)}}}})
    cli._read_stdin_safe = lambda p=payload: p
    buf_out, buf_err = io.StringIO(), io.StringIO()
    args = SimpleNamespace(harness="claude", strict_tests=False, command="hook")
    try:
        with redirect_stdout(buf_out), redirect_stderr(buf_err):
            code = cli._handle_hook(args)
    except SystemExit as exc:
        code = int(exc.code or 0)
    except BaseException as exc:
        outcomes.append(["crash", exc.__class__.__name__ + ": " + str(exc)[:200], ""])
        continue
    err = buf_err.getvalue()
    if "Traceback" in err:
        outcomes.append(["traceback", "", err[:300]])
    elif code not in (0, None):
        outcomes.append(["deny", str(code), (buf_out.getvalue() or err)[:300]])
print(json.dumps(outcomes))
'''


class TestStateConcurrency(unittest.TestCase):
    def test_eight_processes_no_denials_no_exceptions(self):
        with tempfile.TemporaryDirectory(prefix="hb-conc-") as tmp:
            home = os.path.join(tmp, "home")
            cwd = os.path.join(tmp, "project")
            os.makedirs(home)
            os.makedirs(cwd)
            env = dict(os.environ)
            env["HOOKBRAKE_HOME"] = home
            env["PYTHONPATH"] = str(SRC)
            script = WORKER.format(src=str(SRC), calls=CALLS, cwd=cwd)
            script_path = os.path.join(tmp, "worker.py")
            with open(script_path, "w") as fh:
                fh.write(script)
            start = time.time()
            procs = [subprocess.Popen([sys.executable, script_path], env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                     for _ in range(WORKERS)]
            results = [p.communicate(timeout=600) for p in procs]
            elapsed = time.time() - start

            problems = []
            for out, err in results:
                if err.strip():
                    problems.append(("stderr", err.strip()[:300]))
                try:
                    rows = json.loads(out.strip().splitlines()[-1]) if out.strip() else []
                except ValueError:
                    problems.append(("unparseable", out[:200]))
                    continue
                problems.extend(rows)

            total = WORKERS * CALLS
            self.assertEqual(problems, [], f"{len(problems)} problem(s) in {total} calls:\n"
                                           + "\n".join(str(p) for p in problems[:10]))
            per_call_ms = (elapsed * 1000) / total
            self.assertLess(per_call_ms, 1000, f"{per_call_ms:.1f} ms per call is over the budget")

            # The store must actually have been used: a run that silently fell back to no store
            # would pass the assertions above without testing anything.
            db = Path(home) / "state.db"
            self.assertTrue(db.exists(), "no state database was created")
            import sqlite3
            # Closed explicitly, not by the `with` block: that commits but leaves the handle open, and Windows
            # refuses to unlink a file that is still open, so the temporary directory could not be cleaned up.
            conn = sqlite3.connect(str(db))
            try:
                rows = conn.execute("SELECT COUNT(*) FROM tool_calls").fetchone()[0]
            finally:
                conn.close()
            self.assertGreater(rows, 0, "the state database recorded no calls")

    def test_a_held_lock_does_not_stall_or_deny(self):
        """A writer holding the database must not turn a hook call into a wait or a denial."""
        with tempfile.TemporaryDirectory(prefix="hb-lock-") as tmp:
            home = os.path.join(tmp, "home")
            cwd = os.path.join(tmp, "project")
            os.makedirs(home)
            os.makedirs(cwd)
            env = dict(os.environ)
            env["HOOKBRAKE_HOME"] = home
            env["PYTHONPATH"] = str(SRC)

            # one call first, so the database exists. Its wall time is the baseline: interpreter start and imports
            # cost seconds on a loaded macOS runner, and an absolute budget on the locked call measured that instead
            # of the stall the test is about.
            base_start = time.time()
            subprocess.run([sys.executable, "-c", self._one_call(cwd)], env=env,
                           capture_output=True, text=True, timeout=120)
            baseline = time.time() - base_start
            db = Path(home) / "state.db"
            self.assertTrue(db.exists())

            holder = subprocess.Popen([sys.executable, "-c", (
                "import sqlite3, time\n"
                f"c = sqlite3.connect({str(db)!r}, timeout=1)\n"
                "c.execute('BEGIN EXCLUSIVE')\n"
                "c.execute(\"INSERT INTO metrics (session_id, event_type, ts, reason) VALUES ('x','y',0,'')\")\n"
                "print('held', flush=True)\n"
                "time.sleep(20)\n")],
                stdout=subprocess.PIPE, text=True)
            try:
                line = holder.stdout.readline()
                self.assertIn("held", line)
                start = time.time()
                proc = subprocess.run([sys.executable, "-c", self._one_call(cwd)], env=env,
                                      capture_output=True, text=True, timeout=60)
                elapsed = time.time() - start
            finally:
                holder.kill()
                holder.wait(timeout=30)

            self.assertEqual(proc.returncode, 0, f"denied while a lock was held: {proc.stdout[:200]}")
            self.assertNotIn("Traceback", proc.stderr, proc.stderr[:300])
            self.assertLess(elapsed - baseline, 5.0,
                            f"a held lock stalled the hook: {elapsed:.1f}s with the lock against "
                            f"{baseline:.1f}s without it")

    @staticmethod
    def _one_call(cwd: str) -> str:
        return (
            "import io, json, sys\n"
            "from contextlib import redirect_stdout, redirect_stderr\n"
            "from types import SimpleNamespace\n"
            "from hookbrake import cli\n"
            "payload = json.dumps({'hook_event_name': 'PreToolUse', 'session_id': 'locktest',\n"
            f"                      'cwd': {cwd!r}, 'tool_name': 'Bash',\n"
            "                      'tool_input': {'command': 'ls -la'}})\n"
            "cli._read_stdin_safe = lambda: payload\n"
            "o, e = io.StringIO(), io.StringIO()\n"
            "with redirect_stdout(o), redirect_stderr(e):\n"
            "    code = cli._handle_hook(SimpleNamespace(harness='claude', strict_tests=False, command='hook'))\n"
            "sys.exit(code or 0)\n")


if __name__ == "__main__":
    unittest.main()
