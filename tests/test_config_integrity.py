"""HB-12: the config file the user writes and the loader that reads it must agree.

Two defects, both in the gap between "what the dataclass declares" and "what the loader accepts":

- `net_benefit_shadow` is declared `bool` but was listed as an integer field, so a config that set it to `true`
  was rejected as an invalid int and the whole file fell back to defaults. The setting could not be turned on
  at all.
- `compact_shapes` was listed twice, which is harmless today and is exactly how the two lists drift apart.

And one in the writer: `configui.set_value` appended a new key at the end of the file, so in a file that ends
with a `[section]` header the key landed inside that section. The loader reads settings from the top level
only, so the key was written, reported as set, and never applied.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from hookbrake import config, configui
from hookbrake.owneronly import is_owner_only


@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / "hb"
    h.mkdir()
    monkeypatch.setenv("HOOKBRAKE_HOME", str(h))
    return h


def _write(home: Path, body: str) -> Path:
    path = home / "config.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_a_boolean_setting_is_accepted_by_the_loader(home):
    """`net_benefit_shadow = true` used to raise ConfigError: invalid value ... True."""
    _write(home, "net_benefit_shadow = true\n")

    cfg = config.load_config()

    assert cfg.net_benefit_shadow is True


@pytest.mark.parametrize("name", config._BOOL_FIELDS)
def test_every_boolean_setting_can_be_set_from_a_file(home, name):
    """The same class of defect for every boolean: a declared bool the loader refuses is a switch nobody has."""
    _write(home, f"{name} = true\n")

    cfg = config.load_config()

    assert getattr(cfg, name) is True


@pytest.mark.parametrize("name", config._INT_FIELDS)
def test_no_integer_setting_is_declared_as_a_boolean(home, name):
    """And the other direction: an int field must reject a bool rather than silently accept True as 1."""
    _write(home, f"{name} = true\n")

    with pytest.raises(config.ConfigError):
        config.load_config()


def test_no_setting_is_listed_twice():
    """A duplicate is how the field lists drift apart: one entry gets edited, the other keeps the old type."""
    groups = {
        "_BOOL_FIELDS": config._BOOL_FIELDS,
        "_INT_FIELDS": config._INT_FIELDS,
        "_LIST_FIELDS": config._LIST_FIELDS,
        "_ENUM_FIELDS": tuple(config._ENUM_FIELDS),
    }
    for label, names in groups.items():
        duplicates = {n for n in names if list(names).count(n) > 1}
        assert duplicates == set(), f"{label} lists {sorted(duplicates)} more than once"


def test_a_setting_written_to_a_file_ending_in_a_section_lands_at_the_top_level(home):
    """The bug: the key was appended after `[limits]`, so it belonged to that section and was never read."""
    path = _write(home, "redact_secrets = true\n\n[limits]\nmax_pings = 3\n")
    cfg = config.load_config()

    configui.set_value(cfg, "action_log", True)

    text = path.read_text(encoding="utf-8")
    key_line = text.index("action_log = true")
    assert key_line < text.index("[limits]"), "the key was written inside the section"
    assert config.load_config().action_log is True, "the key was written and never applied"


def test_setting_leaves_a_key_of_the_same_name_inside_a_section_alone(home):
    """A name inside a section is not this setting, whatever it is called.

    The loader is deliberately lenient and flattens a section into the top level, so it still reads the
    section's value last. That leniency is not changed here: the writer's job is to leave a line it did not
    write alone, and to put its own key where a TOML reader would call it top-level.
    """
    path = _write(home, "[limits]\nredact_secrets = false\n")
    cfg = config.load_config()

    configui.set_value(cfg, "redact_secrets", True)

    text = path.read_text(encoding="utf-8")
    assert "redact_secrets = false" in text, "the section's own line was rewritten"
    assert text.index("redact_secrets = true") < text.index("[limits]"), "the new key went into the section"


def test_the_write_is_owner_only_and_leaves_no_temporary_file(home):
    path = _write(home, "redact_secrets = true\n")
    cfg = config.load_config()

    configui.set_value(cfg, "action_log", True)

    # The platform's own answer, so this holds where `chmod` does not mean what it means on POSIX.
    assert is_owner_only(path)
    leftovers = [p.name for p in home.iterdir() if p.name.startswith(".")]
    assert leftovers == [], f"a temporary file was left behind: {leftovers}"


def test_unset_removes_only_the_top_level_key(home):
    path = _write(home, "action_log = true\n\n[limits]\naction_log = false\n")
    cfg = config.load_config()

    _path, removed = configui.unset_value(cfg, "action_log")

    assert removed is True
    text = path.read_text(encoding="utf-8")
    assert text.startswith("[limits]") or "action_log = false" in text, "the section's line was removed too"
    assert text.count("action_log") == 1
