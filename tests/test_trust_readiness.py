"""HB-01 and HB-02: a proof covers a build and a command, and a payload the guard could not read is a hole in it."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hookbrake import hostcheck


def home():
    return Path(tempfile.mkdtemp())


class StaleProofTests(unittest.TestCase):
    """HB-01: a proof is about the build and the installed command, not about a host name."""

    def setUp(self):
        self.home = home()
        hostcheck.record_offline("claude", self.home, {"proven": True, "at": "2026-12-24T10:00:00Z",
                                                       "evidence": "deny in the host contract"})

    def test_a_fresh_proof_is_not_stale(self):
        self.assertEqual(hostcheck.verdict("claude", self.home)["state"], hostcheck.OFFLINE_ONLY)

    def test_a_proof_from_another_build_is_stale(self):
        data = hostcheck.load(self.home)
        data["hosts"]["claude"]["offline"]["environment"]["hookbrake"] = "0.5.9"
        data["hosts"]["claude"]["offline"]["environment"]["fingerprint"] = "different"
        hostcheck._save(self.home, data)
        v = hostcheck.verdict("claude", self.home)
        self.assertEqual(v["state"], hostcheck.STALE)
        self.assertIn("0.5.9", v["reason"])

    def test_a_changed_hook_command_is_stale(self):
        data = hostcheck.load(self.home)
        data["hosts"]["claude"]["offline"]["environment"]["fingerprint"] = "different"
        hostcheck._save(self.home, data)
        v = hostcheck.verdict("claude", self.home)
        self.assertEqual(v["state"], hostcheck.STALE)
        self.assertIn("hook command changed", v["reason"])

    def test_the_report_has_a_word_for_it(self):
        data = hostcheck.load(self.home)
        data["hosts"]["claude"]["offline"]["environment"]["fingerprint"] = "different"
        hostcheck._save(self.home, data)
        text = hostcheck.format_report(hostcheck.report(["claude"], self.home))
        self.assertIn("STALE PROOF", text)




if __name__ == "__main__":
    unittest.main()
