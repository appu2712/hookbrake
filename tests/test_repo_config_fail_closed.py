import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hookbrake.config import ConfigError, load_config


def _isolated(w):
    return mock.patch.dict(os.environ, {"HOOKBRAKE_HOME": os.path.join(w, "hb")})


class TestRepoConfigFailsClosed(unittest.TestCase):
    def test_missing_repo_config_is_normal(self):
        with tempfile.TemporaryDirectory() as w, _isolated(w):
            self.assertEqual(load_config(w).max_identical_retries, 3)

    def test_missing_directory_and_not_a_directory_are_normal(self):
        with tempfile.TemporaryDirectory() as w, _isolated(w):
            load_config(os.path.join(w, "nope"))
            f = os.path.join(w, "afile")
            open(f, "w").close()
            load_config(f)

    def test_unparseable_repo_config_raises(self):
        with tempfile.TemporaryDirectory() as w, _isolated(w):
            Path(w, "hookbrake.toml").write_text("max_identical_retries = [\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(w)

    def test_invalid_value_for_known_key_raises_and_unknown_key_only_warns(self):
        with tempfile.TemporaryDirectory() as w, _isolated(w):
            Path(w, "hookbrake.toml").write_text('redact_secrets = "yes"\n', encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(w)
            Path(w, "hookbrake.toml").write_text("totally_unknown = 1\nmax_identical_retries = 2\n", encoding="utf-8")
            with mock.patch("sys.stderr"):
                cfg = load_config(w)
            self.assertEqual(cfg.max_identical_retries, 2)

    def test_valid_tightening_still_applies_and_loosening_still_ignored(self):
        with tempfile.TemporaryDirectory() as w, _isolated(w):
            Path(w, "hookbrake.toml").write_text("max_identical_retries = 2\nstrict_policy = true\nredact_secrets = false\n", encoding="utf-8")
            with mock.patch("sys.stderr"):
                cfg = load_config(w)
            self.assertEqual((cfg.max_identical_retries, cfg.strict_policy, cfg.redact_secrets), (2, True, True))

    def test_override_enabled_invalid_value_raises(self):
        with tempfile.TemporaryDirectory() as w, _isolated(w):
            os.makedirs(os.path.join(w, "hb"))
            Path(w, "hb", "config.toml").write_text("allow_repo_policy_overrides = true\n", encoding="utf-8")
            Path(w, "hookbrake.toml").write_text("max_identical_retries = 0\n", encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_config(w)

    def test_fallback_parser_unsupported_valid_toml_is_an_error_with_recovery_hint(self):
        import hookbrake.config as cfgmod
        with tempfile.TemporaryDirectory() as w, _isolated(w):
            Path(w, "hookbrake.toml").write_text("[[extra]]\nname = 1\n", encoding="utf-8")
            with mock.patch.object(cfgmod, "tomllib", None):
                with self.assertRaises(ConfigError) as ctx:
                    load_config(w)
            self.assertIn("3.11", str(ctx.exception))


@unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs posix modes and a non-root user")
class TestRepoConfigFileAccess(unittest.TestCase):
    def test_unreadable_file_symlink_loop_and_dangling_link_raise(self):
        with tempfile.TemporaryDirectory() as w, _isolated(w):
            a = os.path.join(w, "a"); os.makedirs(a)
            p = os.path.join(a, "hookbrake.toml"); Path(p).write_text("max_identical_retries = 2\n")
            os.chmod(p, 0)
            c = os.path.join(w, "c"); os.makedirs(c)
            os.symlink("hookbrake.toml", os.path.join(c, "hookbrake.toml"))
            d = os.path.join(w, "d"); os.makedirs(d)
            os.symlink("nonexist.toml", os.path.join(d, "hookbrake.toml"))
            try:
                for cwd in (a, c, d):
                    with self.assertRaises(ConfigError, msg=cwd):
                        load_config(cwd)
            finally:
                os.chmod(p, 0o644)
