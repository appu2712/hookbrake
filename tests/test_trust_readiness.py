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


class DegradedPayloadTests(unittest.TestCase):
    """HB-02: a payload the guard could not judge is recorded, and outranks an older proof."""

    def test_degraded_after_a_proof_makes_it_not_proven(self):
        h = home()
        hostcheck.record_offline("codex", h, {"proven": True, "at": "2026-12-24T10:00:00Z", "evidence": "deny"})
        self.assertEqual(hostcheck.verdict("codex", h)["state"], hostcheck.OFFLINE_ONLY)
        hostcheck.record_degraded("codex", h, "a hook payload could not be read")
        v = hostcheck.verdict("codex", h)
        self.assertEqual(v["state"], hostcheck.OFFLINE_ONLY)
        self.assertIn("could not be judged", v["reason"])

    def test_degraded_never_upgrades_anything(self):
        h = home()
        hostcheck.record_degraded("codex", h, "unmapped shape")
        self.assertEqual(hostcheck.verdict("codex", h)["state"], hostcheck.OFFLINE_ONLY)


if __name__ == "__main__":
    unittest.main()
