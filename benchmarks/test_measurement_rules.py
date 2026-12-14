"""The measurement rules: NO-CROSSING, TRUNCATED, and no answer-bearing files in the project.

A pair where no output reached HookBrake's digest floor (10,000 characters by default) cannot say anything
about compaction, so it must not enter the ratio table, exactly as a pair whose arms saw each other does not.
A run that hit --max-turns is truncated rather than measured. And the fixture's check.py can hold the expected
answer, so it must not be copied into the project the model works in.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_bench as ab  # noqa: E402


class FakeClient:
    """Serves a fixed list of shell commands, then says done."""

    model = "fake/model"

    def __init__(self, commands):
        self.plan = list(commands)
        self.commands = list(commands)

    def chat(self, messages, tools):
        if not self.commands:
            # One client instance serves every arm, so refill the plan for the next one.
            self.commands = list(self.plan)
            call = {"id": "c-done", "function": {"name": "done", "arguments": json.dumps({"summary": "x"})}}
        else:
            cmd = self.commands.pop(0)
            call = {"id": "c-run", "function": {"name": "run_shell", "arguments": json.dumps({"command": cmd})}}
        resp = {"choices": [{"message": {"content": "", "tool_calls": [call]}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2}}
        return resp, 1


def make_fixture(root, name="t", check_exit=1, answer_in_check="SECRET-ANSWER"):
    d = Path(root, name)
    d.mkdir(parents=True)
    (d / "task.json").write_text(json.dumps({"prompt": "do the thing", "check": "python check.py", "setup": []}))
    (d / "check.py").write_text(f"# {answer_in_check}\nimport sys\nsys.exit({check_exit})\n")
    (d / "work.txt").write_text("hello\n")
    return {"name": name, "dir": d, "prompt": "do the thing", "check": "python check.py", "setup": []}


class TestProjectContents(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.task = make_fixture(self.t.name)

    def test_check_script_and_spec_are_not_copied_into_the_project(self):
        work = Path(self.t.name, "work")
        work.mkdir()
        dest = ab.prepare(self.task, work, "bare")
        self.assertTrue((dest / "work.txt").exists())
        self.assertFalse((dest / "check.py").exists(), "check.py can hold the answer and must not ship")
        self.assertFalse((dest / "task.json").exists(), "task.json holds the prompt and setup; it must not ship")

    def test_check_still_runs_from_the_fixture(self):
        work = Path(self.t.name, "work2")
        work.mkdir()
        dest = ab.prepare(self.task, work, "bare")
        self.assertFalse(ab.check(self.task, dest), "a check that exits 1 must report failure")
        (Path(self.task["dir"]) / "check.py").write_text("import sys\nsys.exit(0)\n")
        self.assertTrue(ab.check(self.task, dest), "a check that exits 0 must report success")


class TestMeasurementRules(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)

    def _run(self, commands, max_turns=12, name="t"):
        task = make_fixture(self.t.name, name=name)
        work = Path(self.t.name, f"work-{name}")
        work.mkdir()
        return ab.run_arm(task, "bare", FakeClient(commands), max_turns, work, None, None)

    def test_big_output_crosses_the_floor(self):
        row = self._run(["python -c \"print('x' * 20000)\""])
        self.assertGreaterEqual(row["max_raw_output_chars"], ab.DIGEST_FLOOR_CHARS)
        self.assertTrue(row["crossed_floor"])

    def test_small_output_does_not_cross_the_floor(self):
        row = self._run(["echo hi"])
        self.assertLess(row["max_raw_output_chars"], ab.DIGEST_FLOOR_CHARS)
        self.assertFalse(row["crossed_floor"])

    def test_cap_bound_run_is_truncated(self):
        row = self._run(["echo hi"] * 5, max_turns=3)
        self.assertTrue(row["truncated"], "a run that never finished before --max-turns is truncated")
        done_row = self._run(["echo hi"], max_turns=3, name="t2")
        self.assertFalse(done_row["truncated"])

    def test_compaction_marker_gives_the_pre_compaction_size(self):
        # The arm runs without the wrapper, so fake the marker the wrapper prints and check the row reads
        # the before-size out of it rather than the (tiny) text the model saw.
        marker = "\\n[hookbrake: compacted 58,988 -> 2,459 chars (-95.8%) | raw log: /tmp/x.log]\\n"
        row = self._run([f"python -c \"print('{marker}')\""])
        self.assertEqual(row["compactions"], 1)
        self.assertGreaterEqual(row["max_raw_output_chars"], 58_988)
        self.assertTrue(row["crossed_floor"])
        self.assertGreater(row["chars_saved_by_compaction"], 55_000)


class TestReadFilePath(unittest.TestCase):
    """A real PostToolUse hook sees the Read tool's result, so the hook arm must read through the compactor."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.task_dir = Path(self.t.name, "task")
        self.task_dir.mkdir()
        (self.task_dir / "big.txt").write_text("".join(f"line {i} of a file that is too big to read whole\n" for i in range(2000)))
        self.task = {"name": "t", "dir": self.task_dir, "prompt": "x", "check": "python -c 'import sys; sys.exit(1)'", "setup": []}
        self.work = Path(self.t.name, "work")
        self.work.mkdir()
        self.dest = ab.prepare(self.task, self.work, "bare")

    def test_bare_arm_reads_the_whole_file(self):
        out = ab.call_tool("read_file", {"path": "big.txt"}, self.dest, wrap=False)
        self.assertIn("line 1999", out, "the bare arm is the raw baseline and must see the whole file")
        self.assertNotIn("hookbrake: compacted", out)

    def test_hook_arm_reads_through_the_compactor(self):
        if shutil.which("hookbrake") is None:
            self.skipTest("hookbrake is not on PATH; install it with `pip install -e .`")
        out = ab.call_tool("read_file", {"path": "big.txt"}, self.dest, wrap=True)
        self.assertIn("hookbrake: compacted", out, "the hook arm must see the digest, not the raw file")
        self.assertNotIn("line 1000 ", out, "the middle of the file must not reach the model")
        self.assertLess(len(out), 10_000, "the whole point is that the model sees far less than the file")


class TestSummaryRules(unittest.TestCase):
    """main() must keep a NO-CROSSING pair out of the ratio table."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.tasks = Path(self.t.name, "tasks")
        self.tasks.mkdir()
        make_fixture(self.tasks, name="small", check_exit=1)

    def _main(self, commands, arm="both"):
        out = Path(self.t.name, "rows.json")
        old_tasks_dir, old_client, old_prices = ab.TASKS_DIR, ab.Client, ab.PriceBook.load
        old_key = os.environ.get("OPENROUTER_API_KEY")
        os.environ["OPENROUTER_API_KEY"] = "test-key"
        ab.TASKS_DIR = self.tasks
        ab.Client = lambda *a, **k: FakeClient(commands)
        ab.PriceBook.load = classmethod(
            lambda cls, base_url, timeout=20, override=None: cls({}, "test stub"))
        try:
            rc = ab.main(["--task", "small", "--arm", arm, "--model", "fake/model",
                          "--out", str(out), "--transcripts", str(Path(self.t.name, "tr"))])
        finally:
            ab.TASKS_DIR, ab.Client, ab.PriceBook.load = old_tasks_dir, old_client, old_prices
            if old_key is None:
                os.environ.pop("OPENROUTER_API_KEY", None)
            else:
                os.environ["OPENROUTER_API_KEY"] = old_key
        return rc, json.loads(out.read_text())

    def test_no_crossing_pair_is_marked_and_kept_out_of_the_ratio(self):
        rc, rows = self._main(["echo hi"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertTrue(row.get("no_crossing"), row)
            self.assertFalse(row["crossed_floor"])

    def test_crossing_pair_is_not_marked(self):
        rc, rows = self._main(["python -c \"print('x' * 20000)\""])
        self.assertEqual(rc, 0)
        for row in rows:
            self.assertFalse(row.get("no_crossing"), row)
            self.assertTrue(row["crossed_floor"])


if __name__ == "__main__":
    unittest.main()
