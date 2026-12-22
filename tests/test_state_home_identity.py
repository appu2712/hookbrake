"""Where HookBrake keeps its state must be one answer, and building an index must not move it.

The bug this file exists for: repoindex.index_path() computed its own base as
`HOOKBRAKE_HOME or Path.home()/".hookbrake"`, while config._default_home() puts state in
/var/tmp/hookbrake-<uid>/<hash> on a fresh install. Building an index therefore created ~/.hookbrake, and
_default_home()'s "an existing install keeps its history where it already is" test then saw a directory that had not
existed a moment earlier and switched the whole install to it. Config, action log, state.db and artifacts written to
/var/tmp were orphaned, and the user's action_log setting silently turned off as a side effect of an unrelated feature.
"""

import json
import os
from pathlib import Path

import pytest

from hookbrake.config import _default_home, load_config
from hookbrake.repoindex import index_path


def _fresh_home(tmp_path, monkeypatch, *, env_home=None, legacy=None):
    """A HOME of its own, so _state_home() gives this test its own /var/tmp directory.

    USERPROFILE is set as well: `Path.home()` reads USERPROFILE on Windows and HOME everywhere else, and
    _default_home() looks for the legacy install under `Path.home()`. With only HOME set, a Windows run put
    `~/.hookbrake` at C:/Users/runneradmin/.hookbrake - outside the test - never found the legacy install it had
    just created, and fell through to the AppData state directory.
    """
    home = tmp_path / "user-home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("HOOKBRAKE_HOME", raising=False)
    if env_home is not None:
        monkeypatch.setenv("HOOKBRAKE_HOME", str(env_home))
    if legacy is not None:
        (home / ".hookbrake").mkdir()
        for name in legacy:
            content = "action_log = true\n" if name == "config.toml" else ""
            (home / ".hookbrake" / name).write_text(content, encoding="utf-8")
    return home


def test_index_lives_in_the_same_home_the_config_uses(tmp_path, monkeypatch):
    _fresh_home(tmp_path, monkeypatch)
    assert index_path(tmp_path).parent == load_config(None).home_dir


def test_index_follows_hookbrake_home_when_it_is_set(tmp_path, monkeypatch):
    chosen = tmp_path / "chosen-state"
    _fresh_home(tmp_path, monkeypatch, env_home=chosen)
    assert index_path(tmp_path).parent == chosen
    assert load_config(None).home_dir == chosen


def test_index_follows_a_real_legacy_install(tmp_path, monkeypatch):
    home = _fresh_home(tmp_path, monkeypatch, legacy=["config.toml"])
    assert index_path(tmp_path).parent == home / ".hookbrake"
    assert load_config(None).home_dir == home / ".hookbrake"


def test_an_empty_legacy_directory_does_not_move_the_install(tmp_path, monkeypatch):
    """Anything that ever creates the directory used to move the install for good: a stray mkdir, a half install."""
    home = _fresh_home(tmp_path, monkeypatch)
    (home / ".hookbrake").mkdir()
    assert load_config(None).home_dir != home / ".hookbrake", (
        "an empty ~/.hookbrake is not evidence of an install, and must not capture the state directory")


def test_a_populated_legacy_directory_does_move_the_install(tmp_path, monkeypatch):
    home = _fresh_home(tmp_path, monkeypatch, legacy=["state.db"])
    assert load_config(None).home_dir == home / ".hookbrake"


def test_building_an_index_does_not_move_the_home_or_lose_settings(tmp_path, monkeypatch):
    """The whole sequence, in the order a user hits it: a setting, an index build, then the setting is gone."""
    from hookbrake import repoindex

    _fresh_home(tmp_path, monkeypatch)
    before = load_config(None)
    before.home_dir.mkdir(parents=True, exist_ok=True)
    (before.home_dir / "config.toml").write_text("action_log = true\n", encoding="utf-8")
    assert load_config(None).action_log is True

    root = tmp_path / "a-repo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "m.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    repoindex.index_repo(root)

    after = load_config(None)
    assert after.home_dir == before.home_dir, (
        f"building an index moved the state directory: {before.home_dir} -> {after.home_dir}")
    assert after.action_log is True, "the user's action_log setting was lost by an unrelated feature"
    # The home_dir equality above is the assertion; a directory under HOME may exist, it just must not capture state.
