"""The environment-dump and directory-walk shapes.

44% of the characters the guarded arm handed the model in the six archived benchmark transcripts was
environment archaeology: `env | sort`, sys.path dumps, listings of /pkg, site-packages and the home
directory. None of it is the work. These shapes filter the dump to the keys that matter and summarise a
walk to counts, and they must never hide a failure or a failed command.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

from hookbrake.compactor import compact_output
from hookbrake.shapes import compact_env, compact_listing, compact_shape


def env_dump(n=200):
    return "\n".join([f"VAR_{i}=value-{i}" for i in range(n)] + [
        "PATH=/usr/local/bin:/usr/bin:/bin",
        "HOME=/home/me",
        "https_proxy=http://proxy.example:3128",
        "HOOKBRAKE_HOME=/var/tmp/hookbrake-1000/abc",
    ])


def listing(n=120, ext=("py", "js")):
    """An aligned `ls -la` listing: the table shape also handles these, so the walk shape is tested below."""
    return "\n".join(
        f"-rw-r--r-- 1 me me {i * 100:6d} Dec 13 05:42 file{i}.{ext[i % len(ext)]}" for i in range(n)
    )


def walk(n=120):
    """A `find`-style walk: one path per line, not aligned, so no table can claim it."""
    return "\n".join(f"./src/module{i // 10}/file{i}.py" if i % 3 else f"./build/out/file{i}.js"
                      for i in range(n))


class TestEnvShape(unittest.TestCase):
    def test_keeps_what_matters_and_counts_the_rest(self):
        out = compact_env(env_dump(), command="env | sort", exit_code=0)
        self.assertIsNotNone(out)
        for keep in ("PATH=", "HOME=", "https_proxy=", "HOOKBRAKE_HOME="):
            self.assertIn(keep, out)
        self.assertNotIn("VAR_7=value-7", out)
        self.assertIn("environment variables elided", out)
        self.assertLess(len(out), len(env_dump()))

    def test_keeps_a_key_the_command_names(self):
        dump = env_dump() + "\nMY_SECRET_FLAG=1"
        out = compact_env(dump, command="echo $MY_SECRET_FLAG", exit_code=0)
        self.assertIn("MY_SECRET_FLAG=1", out)

    def test_a_failed_command_is_left_alone(self):
        self.assertIsNone(compact_env(env_dump(), command="env", exit_code=1))

    def test_a_dump_inside_a_composite_command_is_shrunk_and_the_rest_kept(self):
        text = "before line\n" + env_dump() + "\n=== after ===\nimportant output\n"
        out = compact_env(text, command="env | sort; echo === after ===; run", exit_code=0)
        self.assertIsNotNone(out)
        self.assertIn("before line", out)
        self.assertIn("important output", out)
        self.assertIn("environment variables elided", out)

    def test_a_short_dump_is_not_touched(self):
        small = "\n".join(f"VAR_{i}=v" for i in range(5))
        self.assertIsNone(compact_env(small, command="env", exit_code=0))

    def test_shape_is_selected_by_name(self):
        picked = compact_shape(env_dump(), command="env", exit_code=0)
        self.assertIsNotNone(picked)
        self.assertEqual(picked[1], "env")


class TestListingShape(unittest.TestCase):
    def test_summarises_a_long_walk_to_counts(self):
        out = compact_listing(listing(), command="ls -la", exit_code=0)
        self.assertIsNotNone(out)
        self.assertIn("entries elided", out)
        self.assertIn(".py", out)
        self.assertIn(".js", out)
        self.assertLess(len(out), len(listing()) // 4)

    def test_a_row_that_mentions_trouble_is_kept(self):
        rows = listing().splitlines()
        rows[60] = "-rw-r--r-- 1 me me     12 Dec 13 05:42 build-error.log"
        out = compact_listing("\n".join(rows), command="ls -la", exit_code=0)
        self.assertIn("build-error.log", out)

    def test_a_failed_walk_is_left_alone(self):
        self.assertIsNone(compact_listing(listing(), command="ls -la", exit_code=1))

    def test_a_short_listing_is_not_touched(self):
        self.assertIsNone(compact_listing("\n".join(listing().splitlines()[:10]), command="ls", exit_code=0))

    def test_a_walk_is_selected_by_name(self):
        picked = compact_shape(walk(), command="find . -type f", exit_code=0)
        self.assertIsNotNone(picked)
        self.assertEqual(picked[1], "listing")

    def test_an_aligned_listing_is_still_handled_by_a_shape(self):
        # an `ls -la` block is also an aligned table; either shape is a summary, neither may lose a failure
        picked = compact_shape(listing(), command="ls -la", exit_code=0)
        self.assertIsNotNone(picked)
        self.assertIn(picked[1], ("listing", "table"))


class TestThroughTheCompactionPipeline(unittest.TestCase):
    """The shape has to arrive with a way back: the artifact, and a pointer to it in the output."""

    def test_env_dump_is_shaped_and_points_at_the_artifact(self):
        with tempfile.TemporaryDirectory() as d:
            res = compact_output(env_dump(), threshold_chars=1000, artifacts_dir=Path(d),
                                 shapes=True, command="env | sort", exit_code=0)
            self.assertTrue(res.was_compacted, res.strategy)
            self.assertIn("env", res.strategy)
            self.assertIn("environment variables elided", res.text)
            self.assertTrue(any(k in res.text for k in ("retrieve", "raw log")), res.text[-400:])
            logs = list(Path(d).glob("*.log"))
            self.assertEqual(len(logs), 1)
            self.assertIn("VAR_199=value-199", logs[0].read_text())   # the full dump is recoverable

    def test_a_failed_command_is_never_shaped(self):
        with tempfile.TemporaryDirectory() as d:
            res = compact_output(env_dump(), threshold_chars=1000, artifacts_dir=Path(d),
                                 shapes=True, command="env | sort", exit_code=2)
            self.assertNotIn("env", res.strategy)
            self.assertNotIn("environment variables elided", res.text)

    def test_a_walk_is_shaped_through_the_pipeline(self):
        with tempfile.TemporaryDirectory() as d:
            res = compact_output(walk(), threshold_chars=1000, artifacts_dir=Path(d),
                                 shapes=True, command="find . -type f", exit_code=0)
            self.assertTrue(res.was_compacted)
            # The preference, not the label: a summarising shape that fits the budget beats a shorter head-and-tail slice,
            # because the summary says what is in the output and two arbitrary slices do not.
            self.assertIn(res.strategy.split("+")[-1], ("listing", "table"))
            self.assertIn("entries elided", res.text)

    def test_head_and_tail_still_win_when_there_is_no_structure_to_summarise(self):
        # The other half of the rule: with nothing to summarise, the log path is the answer, and it says so.
        noise = "".join(f"2026-01-01 INFO step {i} finished with no structure at all\n" for i in range(4000))
        with tempfile.TemporaryDirectory() as d:
            res = compact_output(noise, threshold_chars=1000, artifacts_dir=Path(d), shapes=True)
        self.assertTrue(res.was_compacted)
        self.assertEqual(res.strategy.split("+")[-1], "head_tail")
        self.assertIn("hookbrake omitted", res.text)


if __name__ == "__main__":
    unittest.main()
