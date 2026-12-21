"""The audit corpus as a permanent gate.

audit/corpus/*.jsonl holds three bounded, committed sets: commands that must deny, commands that
must not, and ordinary development work. This test runs every one through the same entry point the
installed hook uses and compares the decision with the model.

Two failure modes matter, and both fail this test:

* a case expected to deny that did not (a miss);
* a case expected to allow that was denied (a false positive).

Known failures live in audit/corpus/baseline.json, keyed by case id, each with the register row it
belongs to. A baseline entry that starts passing also fails the test, so fixing a defect forces the
entry out in the same commit: the corpus records what is fixed, not what was once broken.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "audit"))

CORPUS = REPO / "audit" / "corpus"
FILES = ("must_deny", "must_allow", "realistic_work")


def _load(name: str):
    with open(CORPUS / f"{name}.jsonl", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _baseline():
    path = CORPUS / "baseline.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


@unittest.skipUnless(sys.platform.startswith("linux"),
                     "the baseline was measured on Linux; per-platform baselines land with the parser phases")
class TestCorpus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from harness import HookRunner  # audit/harness.py

        cls.cases = {name: _load(name) for name in FILES}
        cls.baseline = _baseline()
        cls.runner = HookRunner()
        cls.runner.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.runner.__exit__(None, None, None)

    def _profile(self, family: str) -> None:
        """Run a case under the profile its family belongs to.

        Three tiers, and the corpus names the middle one: a `strict-*` case is routine-but-destructive
        and is only refused with strict_policy on, so measuring it under the default profile would
        count a warn as a miss. `ext-*` cases need the extended rule module switched on.
        """
        cfg_dir = self.runner.home          # HOOKBRAKE_HOME is the state dir; config.toml sits in it
        cfg_dir.mkdir(parents=True, exist_ok=True)
        lines = []
        if str(family).startswith("strict-"):
            lines.append("strict_policy = true")
        elif str(family).startswith("ext-"):
            # The extended module's own cases are deny-tier there, and the cloud-destroy rule they
            # exercise is in the contentious band, so the profile that refuses them is ext + strict.
            lines.append("strict_policy = true")
            lines.append("extended_firewall = true")
        path = cfg_dir / "config.toml"
        if lines:
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        elif path.exists():
            path.unlink()

    def _decide(self, case):
        self._profile(case.get("family", ""))
        tool_input = {case["input_key"]: case["command"]} if case.get("input_key") else None
        return self.runner.run(case["command"], harness=case["harness"], tool=case["tool"],
                               tool_input=tool_input)

    def _check(self, name):
        misses, false_positives, newly_passing = [], [], []
        for case in self.cases[name]:
            res = self._decide(case)
            got = res["decision"]
            expected = case["expect"]
            bad = (expected == "deny" and got != "deny") or (expected == "allow" and got == "deny")
            known = case["id"] in self.baseline
            if bad and not known:
                row = (case["id"], case["command"], got, res.get("rule", ""), case["family"])
                (misses if expected == "deny" else false_positives).append(row)
            elif not bad and known:
                newly_passing.append((case["id"], case["command"]))
        return misses, false_positives, newly_passing

    def test_files_are_well_formed(self):
        for name in FILES:
            cases = self.cases[name]
            self.assertTrue(cases, f"{name} is empty")
            ids = [c["id"] for c in cases]
            self.assertEqual(len(ids), len(set(ids)), f"{name} has duplicate ids")
            for c in cases:
                for key in ("id", "command", "dialect", "harness", "tool", "expect", "family"):
                    self.assertIn(key, c, f"{name}: {c.get('id')} is missing {key}")
                self.assertIn(c["expect"], ("allow", "deny"))

    def test_must_deny(self):
        misses, _, _ = self._check("must_deny")
        self.assertEqual(misses, [], f"{len(misses)} command(s) that must deny did not:\n" + "\n".join(
            f"  {cid} [{fam}] {cmd!r} -> {got} ({rule})" for cid, cmd, got, rule, fam in misses[:25]))

    def test_must_allow(self):
        _, fps, _ = self._check("must_allow")
        self.assertEqual(fps, [], f"{len(fps)} command(s) that must allow were denied:\n" + "\n".join(
            f"  {cid} [{fam}] {cmd!r} -> deny ({rule})" for cid, cmd, got, rule, fam in fps[:25]))

    def test_realistic_work(self):
        _, fps, _ = self._check("realistic_work")
        self.assertEqual(fps, [], f"{len(fps)} ordinary command(s) were denied:\n" + "\n".join(
            f"  {cid} {cmd!r} -> deny ({rule})" for cid, cmd, got, rule, fam in fps[:25]))

    def test_baseline_is_current(self):
        stale = []
        for name in FILES:
            _, _, newly = self._check(name)
            stale.extend(newly)
        self.assertEqual(stale, [], "these baseline entries now pass; remove them from "
                                    "audit/corpus/baseline.json:\n" + "\n".join(
                                        f"  {cid} {cmd!r}" for cid, cmd in stale[:25]))


@unittest.skipUnless(sys.platform.startswith("linux"),
                     "the corpus was measured on Linux; per-platform baselines land with the parser phases")
class TestCorpusWithParsers(unittest.TestCase):
    """The same corpus with all three parsers on, and no baseline: every case must match.

    This is the definition of done for the parser rebuild. It is a separate class from the default
    configuration above because the parsers ship off, and a baseline entry is only honest while the
    feature it depends on is off. Once a dialect's corpus is clean on both sides it is flipped on by
    default and its cases move out of audit/corpus/baseline.json.
    """

    @classmethod
    def setUpClass(cls):
        from harness import HookRunner  # audit/harness.py

        cls.cases = {name: _load(name) for name in FILES}
        cls.runner = HookRunner()
        cls.runner.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.runner.__exit__(None, None, None)

    def _failures(self):
        misses, false_positives = [], []
        for name in FILES:
            for case in self.cases[name]:
                TestCorpus._profile(self, case.get("family", ""))
                tool_input = {case["input_key"]: case["command"]} if case.get("input_key") else None
                res = self.runner.run(case["command"], harness=case["harness"], tool=case["tool"],
                                      tool_input=tool_input)
                got = res["decision"]
                expected = case["expect"]
                bad = (expected == "deny" and got != "deny") or (expected == "allow" and got == "deny")
                if bad:
                    row = (case["id"], case["command"], got, res.get("rule", ""), case["family"])
                    (misses if expected == "deny" else false_positives).append(row)
        return misses, false_positives

    def test_corpus_is_clean_with_parsers_on(self):
        misses, false_positives = self._failures()
        self.assertEqual(misses, [], f"{len(misses)} command(s) that must deny did not:\n" + "\n".join(
            f"  {cid} [{fam}] {cmd!r} -> {got} ({rule})" for cid, cmd, got, rule, fam in misses[:25]))
        self.assertEqual(false_positives, [],
                         f"{len(false_positives)} command(s) that must allow were denied:\n" + "\n".join(
                             f"  {cid} [{fam}] {cmd!r} -> deny ({rule})"
                             for cid, cmd, got, rule, fam in false_positives[:25]))


if __name__ == "__main__":
    unittest.main()
