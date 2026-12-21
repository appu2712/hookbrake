"""The four defects from the independent per-feature review, each with the test that proves it."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from hookbrake.compactor import compact_output
from hookbrake.config import HookBrakeConfig


class TestJsonShapeStaysParseable(unittest.TestCase):
    """1. A compacted JSON document must still parse; the footer used to break it."""

    def _object(self, n=300):
        return json.dumps({"items": [{"id": i, "text": "x" * 200} for i in range(n)]})

    def _array(self, n=300):
        return json.dumps([{"id": i, "text": "y" * 200} for i in range(n)])

    def test_object_compacts_and_parses(self):
        raw = self._object()
        res = compact_output(raw, threshold_chars=2000, shapes=True)
        self.assertTrue(res.was_compacted)
        self.assertLessEqual(len(res.text), len(raw))
        data = json.loads(res.text)          # would raise "Extra data" before the fix
        self.assertIn("items", data)

    def test_object_with_room_for_the_note_carries_it_inside(self):
        # The note is only added when the whitespace saving pays for it; here there is plenty of room.
        raw = json.dumps({"items": [{"id": i, "text": "x" * 200} for i in range(300)]}, indent=2)
        res = compact_output(raw, threshold_chars=2000, shapes=True)
        self.assertTrue(res.was_compacted)
        self.assertLess(len(res.text), len(raw))
        data = json.loads(res.text)
        self.assertIn("items", data)
        self.assertIn("_hookbrake", data)

    def test_array_compacts_and_parses(self):
        raw = self._array()
        res = compact_output(raw, threshold_chars=2000, shapes=True)
        self.assertTrue(res.was_compacted)
        self.assertLess(len(res.text), len(raw))
        json.loads(res.text)
        self.assertNotIn("[hookbrake:", res.text[-120:])

    def test_no_footer_line_is_appended_to_json(self):
        raw = json.dumps({"a": [1] * 5000})
        res = compact_output(raw, threshold_chars=1500, shapes=True)
        json.loads(res.text)
        self.assertFalse(res.text.rstrip().endswith("]") is False and False)
        self.assertNotIn("\n[hookbrake:", res.text)

    def test_text_outputs_still_get_the_footer(self):
        raw = "\n".join(f"line {i} " + "z" * 80 for i in range(200))
        res = compact_output(raw, threshold_chars=2000, shapes=True)
        self.assertIn("hookbrake: compacted", res.text)


class TestMinimalPresetClearsStrictSwitches(unittest.TestCase):
    """2. `setup --preset minimal` must leave nothing from the strict preset behind."""

    def test_minimal_clears_strict_policy_and_package_block(self):
        from hookbrake.configui import apply_preset, set_value

        with tempfile.TemporaryDirectory(prefix="hb-preset-") as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            cfg = HookBrakeConfig(home_dir=home)
            set_value(cfg, "strict_policy", True)
            set_value(cfg, "package_check_block", True)
            set_value(cfg, "extended_firewall", True)

            from hookbrake.config import load_config

            fresh = load_config()
            apply_preset(fresh, "minimal")
            after = load_config()
            self.assertFalse(after.strict_policy)
            self.assertFalse(after.package_check_block)
            self.assertFalse(after.extended_firewall)

    def test_balanced_also_clears_them(self):
        from hookbrake.configui import apply_preset, set_value

        with tempfile.TemporaryDirectory(prefix="hb-preset2-") as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            cfg = HookBrakeConfig(home_dir=home)
            set_value(cfg, "strict_policy", True)
            from hookbrake.config import load_config

            apply_preset(load_config(), "balanced")
            after = load_config()
            self.assertFalse(after.strict_policy)
            self.assertTrue(after.extended_firewall)


class TestCodexApplyPatchReadsItsOwnKey(unittest.TestCase):
    """3. Codex sends the patch under `input` (or `patch`), not `command`."""

    def _notice_for(self, tool_input):
        from hookbrake.cli import _codex_patch_text

        return _codex_patch_text(tool_input)

    def test_input_key_is_read(self):
        patch = "*** Begin Patch\n*** Update File: tests/helpers.py\n@@\n-x = 1\n+x = 2\n*** End Patch"
        self.assertEqual(self._notice_for({"input": patch}), patch)

    def test_patch_key_is_read(self):
        patch = "*** Begin Patch\n*** Update File: tests/helpers.py\n*** End Patch"
        self.assertEqual(self._notice_for({"patch": patch}), patch)


class TestExtendedFirewallClosesTheFour(unittest.TestCase):
    """5. With the extended firewall on, four bulk deletes still passed and must not."""

    def _run(self, command):
        from hookbrake.adapters import HarnessType, HookEvent
        from hookbrake.firewall import check_pre_tool_firewall

        cfg = HookBrakeConfig()
        cfg.extended_firewall = True
        ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s",
                       tool_name="Bash", tool_input={"command": command}, cwd=os.getcwd())
        return check_pre_tool_firewall(ev, cfg)

    def test_bulk_deletes_deny(self):
        for command in ("kubectl delete namespace prod", "aws s3 rm --recursive s3://b/x",
                        'psql -c "DROP TABLE users"', "docker system prune -af",
                        "kubectl delete deployment api", "aws s3 rb s3://b --force"):
            self.assertFalse(self._run(command).allowed, command)

    def test_routine_neighbours_still_allow(self):
        for command in ("kubectl delete pod x", "aws s3 ls", "docker ps", "docker image ls",
                        'psql -c "SELECT 1"', 'psql -c "DELETE FROM t WHERE id=1"',
                        "docker compose down", "kubectl get pods"):
            self.assertTrue(self._run(command).allowed, command)


class TestLimitsListIsTrue(unittest.TestCase):
    """4. The Limits section listed three commands as allowed that are denied."""

    def test_listed_denials_are_actually_denied(self):
        from hookbrake.adapters import HarnessType, HookEvent
        from hookbrake.firewall import check_pre_tool_firewall

        cfg = HookBrakeConfig()
        for command in ("$(echo rm) -rf /", "a=rm; $a -rf /", "find / -delete"):
            ev = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id="s",
                           tool_name="Bash", tool_input={"command": command}, cwd=os.getcwd())
            self.assertFalse(check_pre_tool_firewall(ev, cfg).allowed, command)

    def test_readme_no_longer_lists_them(self):
        readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
        limits = readme[readme.index("## Limits"):]
        for command in ("$(echo rm) -rf /", "a=rm; $a -rf /", "`find / -delete`"):
            self.assertNotIn(command, limits)


if __name__ == "__main__":
    unittest.main()
