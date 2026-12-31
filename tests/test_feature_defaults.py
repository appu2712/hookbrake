"""Every optional feature is off by default, switchable on its own, and fail-safe.

The rule this file pins: a feature that ships must not change behaviour until someone turns it on,
must be switchable without touching the others, and must never stop a command when it breaks.

Two features are on by default now, and they are named here rather than absorbed silently. Each was measured at zero
false denials across the 1181 benign corpus commands before the flip, and each closes attack cases a bare install
otherwise misses: extended_firewall closes 3, package_check closes 9. A third feature cannot join this list without
changing this line, which is the point.
"""

DEFAULTS_ON = {"extended_firewall", "package_check"}

import os
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from hookbrake import features
from hookbrake.config import HookBrakeConfig, load_config
from hookbrake.configui import FEATURE_INFO, features_table


class DefaultStateTests(unittest.TestCase):
    def test_only_the_named_features_default_on(self):
        on = {switch for name, _summary, switch in FEATURE_INFO
              if switch is not None and getattr(HookBrakeConfig(), switch)}
        self.assertEqual(DEFAULTS_ON, on,
                         "the set of features that default to on changed: " + ", ".join(sorted(on)))

    def test_features_table_shows_each_switch_as_it_defaults(self):
        # A host is pinned so this test is about defaults, not about what happens to be installed on the machine
        # running it: a host-limited feature reports `n/a` when no installed host can carry it.
        table = features_table(HookBrakeConfig(), hosts=["claude"])
        for name, _summary, switch in FEATURE_INFO:
            if switch is None:
                continue
            line = next(l for l in table.splitlines() if l.strip().startswith(name + " "))
            expected = "on" if switch in DEFAULTS_ON else "off"
            self.assertIn(expected, line, line)

    def test_switchless_features_are_listed_as_commands_or_settings(self):
        """No switch means either a command you run or (protected-paths) a setting you fill in."""
        table = features_table(HookBrakeConfig())
        for name, _summary, switch in FEATURE_INFO:
            if switch is not None:
                continue
            line = next(l for l in table.splitlines() if l.strip().startswith(name + " "))
            expected = "config" if name == "protected-paths" else "command"
            self.assertIn(expected, line, line)

    def test_every_registered_feature_is_in_the_table(self):
        table = features_table(HookBrakeConfig())
        for name in features.FEATURES:
            self.assertIn(name, table)

    def test_caps_off_by_default_even_with_limits_set(self):
        """A limit without the switch must cap nothing: the switch is the one control."""
        cfg = HookBrakeConfig(session_max_steps=1, session_max_same_command=1, session_max_minutes=1)
        self.assertFalse(cfg.session_caps_enabled)

    def test_config_round_trip_leaves_other_defaults_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            (home / "config.toml").write_text("redact_secrets = true\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(home)}):
                cfg = load_config()
        self.assertTrue(cfg.redact_secrets)
        for name, _summary, switch in FEATURE_INFO:
            if switch is None:
                continue
            self.assertEqual(switch in DEFAULTS_ON, getattr(cfg, switch),
                             f"{name} changed state from an unrelated setting")


class EnvSwitchTests(unittest.TestCase):
    def test_every_feature_honours_the_disable_list(self):
        for name in features.FEATURES:
            called = []
            with mock.patch.dict(os.environ, {"HOOKBRAKE_DISABLE": name}):
                got = features.run_feature(name, lambda: called.append(1) or "ran", "default")
            self.assertEqual("default", got, name)
            self.assertEqual([], called, name)

    def test_all_disables_every_feature(self):
        for name in features.FEATURES:
            with mock.patch.dict(os.environ, {"HOOKBRAKE_DISABLE": "all"}):
                self.assertEqual("default", features.run_feature(name, lambda: "ran", "default"), name)

    def test_disable_list_ignores_case_and_spacing(self):
        with mock.patch.dict(os.environ, {"HOOKBRAKE_DISABLE": " Caps ; budget "}):
            self.assertTrue(features.feature_disabled("caps"))
            self.assertTrue(features.feature_disabled("budget"))
            self.assertFalse(features.feature_disabled("shapes"))

    def test_an_unknown_name_disables_nothing(self):
        with mock.patch.dict(os.environ, {"HOOKBRAKE_DISABLE": "not-a-feature"}):
            self.assertEqual("ran", features.run_feature("caps", lambda: "ran", "default"))


class FailSafeTests(unittest.TestCase):
    def test_every_feature_returns_its_default_on_error(self):
        for name in features.FEATURES:
            def boom():
                raise RuntimeError("boom")
            with mock.patch.dict(os.environ, {"HOOKBRAKE_DISABLE": ""}):
                self.assertEqual("default", features.run_feature(name, boom, "default"), name)

    def test_error_note_names_the_feature(self):
        def boom():
            raise ValueError("bad")
        import io
        from contextlib import redirect_stderr
        err = io.StringIO()
        with redirect_stderr(err), mock.patch.dict(os.environ, {"HOOKBRAKE_DISABLE": ""}):
            features.run_feature("shapes", boom, None)
        self.assertIn("'shapes' skipped", err.getvalue())

    def test_metric_is_recorded_when_a_store_is_given(self):
        store = mock.Mock()

        def boom():
            raise RuntimeError("x")

        with mock.patch.dict(os.environ, {"HOOKBRAKE_DISABLE": ""}):
            features.run_feature("budget", boom, None, store=store, session_id="s1")
        store.record_metric.assert_called_once()
        self.assertEqual("feature_error", store.record_metric.call_args[0][1])


class CapsSwitchTests(unittest.TestCase):
    """The switch is the control: off with limits set does nothing, on with no limits does nothing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()

    def decisions(self, config_body, count=6):
        (self.home / "config.toml").write_text(config_body, encoding="utf-8")
        import io as _io
        import json as _json
        import sys as _sys
        from contextlib import redirect_stderr, redirect_stdout

        seen = []
        for i in range(count):
            event = {"hook_event_name": "PreToolUse", "session_id": "s1", "tool_name": "Bash",
                     "tool_input": {"command": f"echo {i}"}, "cwd": "."}
            out, err = _io.StringIO(), _io.StringIO()
            stdin = _io.TextIOWrapper(_io.BytesIO(_json.dumps(event).encode()), encoding="utf-8")
            with mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": str(self.home), "HOOKBRAKE_DISABLE": ""}), \
                    mock.patch.object(_sys, "stdin", stdin), redirect_stdout(out), redirect_stderr(err):
                from hookbrake import cli
                code = cli.main(["hook"])
            seen.append((code, out.getvalue(), err.getvalue()))
        return seen

    def test_switch_off_with_limits_set_is_identical_to_no_caps_at_all(self):
        off_with_limits = self.decisions(
            "session_caps_enabled = false\nsession_max_steps = 2\nsession_max_same_command = 2\nsession_max_minutes = 1\n")
        self.setUp()
        plain = self.decisions("")
        self.assertEqual(plain, off_with_limits)
        for code, out, err in off_with_limits:
            self.assertEqual(0, code)
            self.assertNotIn("deny", out)
            self.assertNotIn("cap", (out + err).lower())

    def test_switch_on_with_no_limits_is_identical_to_off(self):
        on_no_limits = self.decisions("session_caps_enabled = true\n")
        self.setUp()
        off = self.decisions("")
        self.assertEqual(off, on_no_limits)


class FeatureTableWordingTests(unittest.TestCase):
    """The table must not promise behaviour the defaults do not deliver."""

    def test_budget_line_says_warn_only_because_that_is_the_default(self):
        cfg = HookBrakeConfig()
        self.assertTrue(cfg.project_budget_warn_only)
        table = features_table(cfg)
        line = next(l for l in table.splitlines() if l.strip().startswith("budget "))
        self.assertIn("Warn at 80% and at 100%", line)
        self.assertIn("blocking off", line)
        self.assertNotIn("block at 100%", line)

    def test_budget_line_says_block_when_blocking_is_enabled(self):
        cfg = HookBrakeConfig(project_budget_warn_only=False)
        table = features_table(cfg)
        line = next(l for l in table.splitlines() if l.strip().startswith("budget "))
        self.assertIn("block at 100%", line)
        self.assertNotIn("blocking off", line)

    def test_no_other_line_changes_with_that_setting(self):
        on = features_table(HookBrakeConfig())
        off = features_table(HookBrakeConfig(project_budget_warn_only=False))
        diff = [(a, b) for a, b in zip(on.splitlines(), off.splitlines()) if a != b]
        self.assertEqual(1, len(diff))
        self.assertIn("budget", diff[0][0])
