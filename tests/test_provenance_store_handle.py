"""The provenance store closes its own database handle, so the directory can be deleted after use.

Why this is its own test. On POSIX an open file can be unlinked, so a store that never closed its
connection looked fine on every Linux and macOS cell. On Windows the same store made
`tempfile.TemporaryDirectory` cleanup fail with `PermissionError: [WinError 32]` on
`provenance.db`, which is how it showed up on the 3.12 and 3.14 cells of the provenance branch.
The assertion that catches it is the deletion, not a handle count: it is the operation Windows
refuses and POSIX allows.
"""
from __future__ import annotations

import contextlib
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from hookbrake.provenance_store import ProvenanceStore


class TheStoreReleasesItsFile(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.store = ProvenanceStore(self.home)

    def tearDown(self):
        # The store must be deletable without the caller closing anything.
        self._tmp.cleanup()

    def test_every_path_the_store_has_leaves_the_file_deletable(self):
        self.assertTrue(self.store.available())

        entry = self.store.add_entry("s1", "read", "tool", "untrusted", [("k", "v")], digest="d1")
        self.assertGreater(entry, 0)
        self.assertEqual(len(self.store.entries("s1")), 1)
        self.assertIn("k:v", self.store.values_by_trust("s1", "untrusted"))

        target = str(self.home / "out.txt")
        self.store.add_write("s1", target, "write", entry)
        self.assertIn(target, self.store.tainted_paths("s1"))

        self.store.save_baseline("s1", [("repo", "a.py")])
        self.assertTrue(self.store.has_baseline("s1"))
        self.assertEqual(self.store.baseline("s1"), {"repo": {"a.py"}})

        self.store.create_approval("req1", "s1", "digest", time.time() + 60, "why")
        self.assertEqual(self.store.approval("req1")["request_id"], "req1")
        self.assertEqual(len(self.store.pending("s1")), 1)
        self.assertTrue(self.store.mark_approved("req1"))
        self.assertEqual(self.store.consume("s1", "digest"), "req1")

        self.store.set_verifier("salt", "hash")
        self.assertEqual(self.store.get_verifier(), ("salt", "hash"))

        # The caller never called close(). Nothing may be holding the file now.
        self._assert_deletable()

    def test_a_read_that_fails_still_leaves_the_file_deletable(self):
        self.store.add_entry("s1", "read", "tool", "untrusted", [("k", "v")])

        # Break the schema underneath the store so the next read raises and takes the _fail path.
        # closing, not `with conn`, for the same reason the store needs it: this test would otherwise
        # fail on Windows for its own leaked handle and say nothing about the store.
        with contextlib.closing(sqlite3.connect(str(self.home / "provenance.db"))) as conn:
            with conn:
                conn.execute("DROP TABLE entries")

        self.assertEqual(self.store.entries("s1"), [])
        self.assertFalse(self.store.available())

        self._assert_deletable()

    def _assert_deletable(self):
        # On Windows this is the line that raises WinError 32 while a handle is open.
        shutil.rmtree(self.home)
        self.assertFalse(self.home.exists())


if __name__ == "__main__":
    unittest.main()
