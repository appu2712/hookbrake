"""The package check must not turn a slow registry into a slow hook.

It used to look names up one at a time with a 2 second timeout each, so a five-package install on an uncached machine
could spend ten seconds inside a pre-tool hook. Now the lookups run concurrently under one deadline for the whole
command, and anything that has not answered by then is unknown, skipped, and cached as unknown for a short window.
"""

import time

import pytest

from hookbrake import packagecheck
from hookbrake.config import HookBrakeConfig


def _config(tmp_path):
    cfg = HookBrakeConfig()
    cfg.home_dir = tmp_path
    return cfg


def test_a_five_package_install_returns_within_the_budget(tmp_path, monkeypatch):
    """Five slow lookups must cost one deadline, not five timeouts."""
    def slow(eco, name, timeout=packagecheck.TIMEOUT_S):
        time.sleep(5)
        return True

    monkeypatch.setattr(packagecheck, "_fetch_exists", slow)
    cmd = "pip install alpha beta gamma delta epsilon"
    start = time.monotonic()
    missing = packagecheck.find_missing_packages(cmd, _config(tmp_path))
    elapsed = time.monotonic() - start
    assert missing == []
    assert elapsed < packagecheck.BUDGET_S + 0.35, f"a five-package lookup took {elapsed:.2f}s"


def test_a_definite_miss_still_warns(tmp_path, monkeypatch):
    def fetch(eco, name, timeout=packagecheck.TIMEOUT_S):
        return name != "reqeusts"

    monkeypatch.setattr(packagecheck, "_fetch_exists", fetch)
    missing = packagecheck.find_missing_packages("pip install reqeusts requests", _config(tmp_path))
    assert missing == [("pypi", "reqeusts")]


def test_a_timeout_is_cached_as_unknown_so_the_next_command_is_fast(tmp_path, monkeypatch):
    calls = {"n": 0}

    def slow(eco, name, timeout=packagecheck.TIMEOUT_S):
        calls["n"] += 1
        time.sleep(5)
        return True

    monkeypatch.setattr(packagecheck, "_fetch_exists", slow)
    cfg = _config(tmp_path)
    packagecheck.find_missing_packages("pip install alpha", cfg)
    first = calls["n"]
    start = time.monotonic()
    packagecheck.find_missing_packages("pip install alpha", cfg)
    elapsed = time.monotonic() - start
    assert calls["n"] == first, "an unknown answer was not cached and the lookup was paid again"
    assert elapsed < 0.05, f"a warm unknown cache still cost {elapsed:.3f}s"


def test_a_warm_positive_cache_does_no_lookups(tmp_path, monkeypatch):
    monkeypatch.setattr(packagecheck, "_fetch_exists", lambda eco, name, timeout=packagecheck.TIMEOUT_S: True)
    cfg = _config(tmp_path)
    packagecheck.find_missing_packages("pip install requests", cfg)
    calls = {"n": 0}

    def counted(eco, name, timeout=packagecheck.TIMEOUT_S):
        calls["n"] += 1
        return True

    monkeypatch.setattr(packagecheck, "_fetch_exists", counted)
    start = time.monotonic()
    packagecheck.find_missing_packages("pip install requests", cfg)
    assert calls["n"] == 0 and time.monotonic() - start < 0.05


@pytest.mark.parametrize("cmd", ["ls -la", "git status", "python -m pytest", "cat requirements.txt"])
def test_a_command_that_installs_nothing_does_no_lookups(tmp_path, monkeypatch, cmd):
    def boom(eco, name, timeout=packagecheck.TIMEOUT_S):
        raise AssertionError("a lookup was made for a command that installs nothing")

    monkeypatch.setattr(packagecheck, "_fetch_exists", boom)
    assert packagecheck.find_missing_packages(cmd, _config(tmp_path)) == []
