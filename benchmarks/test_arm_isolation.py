"""The two arms must not be able to see each other, and a pair that did is void.

On 2026-12-13 the jsbf hookbrake arm read ../jsbf-bare/src and ran the build inside the bare arm's
directory, because both arms shared one temp directory and the sibling was named after the other arm.
These tests pin the fix: one neutral root per arm, and a void verdict when an arm's transcript names
the other arm's root. No API key and no model needed.

Run: python benchmarks/test_arm_isolation.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import agent_bench  # noqa: E402


class ArmIsolationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.roots: list[Path] = []

    def tearDown(self) -> None:
        for root in self.roots:
            shutil.rmtree(root, ignore_errors=True)

    def test_each_arm_gets_its_own_root_with_a_neutral_name(self) -> None:
        task = agent_bench.load_task("jsbf")
        roots = {arm: agent_bench.arm_workspace() for arm in ("bare", "hookbrake")}
        self.roots.extend(roots.values())
        self.assertNotEqual(roots["bare"], roots["hookbrake"])
        for arm, root in roots.items():
            name = root.name.lower()
            for word in ("bare", "hookbrake", "jsbf", task["name"].lower()):
                self.assertNotIn(word, name, f"{arm} root name leaks {word}: {name}")
            dest = agent_bench.prepare(task, root, arm)
            self.assertEqual(dest, root / "proj")
            self.assertTrue((dest / "package.json").is_file(), "the fixture's own files must be there")
            self.assertFalse((dest / "task.json").exists(), "the spec must not ship into the project")
            self.assertFalse((dest / "check.py").exists(), "the check can hold the answer; it must not ship")
        # neither project path contains the other arm's root
        self.assertNotIn(str(roots["hookbrake"]), str(roots["bare"] / "proj"))
        self.assertNotIn(str(roots["bare"]), str(roots["hookbrake"] / "proj"))

    def test_leaked_flags_the_other_root(self) -> None:
        task = agent_bench.load_task("jsbf")
        roots = {arm: agent_bench.arm_workspace() for arm in ("bare", "hookbrake")}
        self.roots.extend(roots.values())
        transcript_dir = Path(tempfile.mkdtemp(prefix="tr-"))
        self.roots.append(transcript_dir)
        log = transcript_dir / "run.log"
        log.write_text(
            "turn 6: request attempts=1\n"
            f'  call run_shell {{"command": "ls -1 ../{roots["bare"].name}/proj/src"}}\n',
            encoding="utf-8",
        )
        reason = agent_bench.leaked(log, roots["bare"])
        self.assertTrue(reason, "a transcript naming the other arm's root must be flagged")

    def test_leaked_is_quiet_without_the_other_root(self) -> None:
        transcript_dir = Path(tempfile.mkdtemp(prefix="tr-"))
        self.roots.append(transcript_dir)
        log = transcript_dir / "run.log"
        log.write_text('turn 1: request attempts=1\n  call run_shell {"command": "ls"}\n', encoding="utf-8")
        self.assertEqual(agent_bench.leaked(log, Path("/tmp/ws-not-this-one")), "")
        self.assertEqual(agent_bench.leaked(None, Path("/tmp/anything")), "")
        self.assertEqual(agent_bench.leaked(transcript_dir / "missing.log", Path("/tmp/anything")), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
