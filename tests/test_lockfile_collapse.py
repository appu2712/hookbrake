import unittest

from hookbrake.compactor import compact_output


def diff(path, n=40):
    body = "".join(f"+line {i}\n" for i in range(n))
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1,{n} @@\n{body}"


class TestLockfileMatching(unittest.TestCase):
    def test_exact_lockfile_names_collapse(self):
        # 400 lines, not 40: a 432-character diff saves 275 characters when it is collapsed, and the worth-it gate
        # refuses a compaction that cannot save 2,000 - correctly, since the reader would spend more attention on the
        # note than the fold saved. The fixture is the same lockfile diff at a size where the collapse pays.
        for p in ("yarn.lock", "web/package-lock.json", "app/dist/bundle.min.js"):
            with self.subTest(p=p):
                self.assertIn("collapsed", compact_output(diff(p, 400), 2500).text)

    def test_lookalike_names_are_kept(self):
        for p in ("docs/yarn.lock.md", "src/my-package-lock.json.py", "notes/uv.lock.txt"):
            with self.subTest(p=p):
                self.assertNotIn("collapsed", compact_output(diff(p, 5), 10000).text)
                self.assertIn("+line 3", compact_output(diff(p, 5), 10000).text)


if __name__ == "__main__":
    unittest.main()
