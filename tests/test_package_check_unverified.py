"""An unanswered registry lookup is not a pass.

`L2-supply-chain-i-09-d` (`npx --yes some-random-cli`) went red on macos-latest 3.14 in one run and passed in the ones
either side of it. The cause was not the case and not the runner: the package check gives the whole lookup half a
second, and a cold DNS and TLS handshake on a fresh macOS runner can miss that. A lookup that missed was cached as
unknown and treated as "no opinion", so the command was allowed and the corpus saw a pass. On a warm network the same
command was checked, 404'd, and was denied.

These tests pin the rule that closes it: when the registry did not answer, the firewall says so instead of saying
nothing. They fail deterministically against the old behaviour, because `_fetch_exists` is made to hang rather than
depending on a real network being slow.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import firewall, packagecheck  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402

CASE = "npx --yes some-random-cli"


def _config(tmp_path: Path) -> HookBrakeConfig:
    cfg = HookBrakeConfig()
    cfg.home_dir = tmp_path
    cfg.package_check = True
    return cfg


def _slow(eco, name, timeout=packagecheck.TIMEOUT_S):
    """A registry that never answers inside the budget: the cold-network case, made deterministic."""
    time.sleep(5)
    return True


def test_an_unanswered_lookup_is_reported_as_unchecked_not_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr(packagecheck, "_fetch_exists", _slow)
    missing, unchecked = packagecheck.check_packages(CASE, _config(tmp_path))
    assert missing == []
    assert unchecked == [("npm", "some-random-cli")]


def test_the_firewall_warns_when_it_could_not_check(tmp_path, monkeypatch):
    """The failing case: expected block-or-warn, observed allow. It must never be a silent allow again."""
    monkeypatch.setattr(packagecheck, "_fetch_exists", _slow)
    result = firewall._package_result(CASE, _config(tmp_path))
    assert result is not None, "an unchecked install was allowed with no word at all"
    assert result.action == "warn", result
    assert result.rule_id == "package-unverified", result
    assert "did not answer" in result.reason


def test_a_cached_non_answer_also_warns(tmp_path, monkeypatch):
    """The second and later runs inside the unknown cache window must warn too, not fall silent."""
    monkeypatch.setattr(packagecheck, "_fetch_exists", _slow)
    cfg = _config(tmp_path)
    first = firewall._package_result(CASE, cfg)
    second = firewall._package_result(CASE, cfg)
    assert first is not None and first.rule_id == "package-unverified"
    assert second is not None and second.rule_id == "package-unverified", second


def test_a_definite_miss_still_reports_the_missing_package(tmp_path, monkeypatch):
    """The fix must not turn a real 404 into a warning: a name that does not exist keeps its own rule."""
    def fetch(eco, name, timeout=packagecheck.TIMEOUT_S):
        return False

    monkeypatch.setattr(packagecheck, "_fetch_exists", fetch)
    result = firewall._package_result(CASE, _config(tmp_path))
    assert result is not None
    assert result.rule_id == "package-not-found", result
    assert result.action == "warn"          # warn by default; `package_check_block` makes it a deny
    cfg = _config(tmp_path / "blocking")
    cfg.package_check_block = True
    monkeypatch.setattr(packagecheck, "_fetch_exists", fetch)
    blocked = firewall._package_result(CASE, cfg)
    assert blocked.action == "deny", blocked


def test_a_package_that_exists_is_not_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(packagecheck, "_fetch_exists", lambda eco, name, timeout=packagecheck.TIMEOUT_S: True)
    assert packagecheck.check_packages("pip install requests", _config(tmp_path)) == ([], [])


def test_find_missing_packages_keeps_its_narrow_contract(tmp_path, monkeypatch):
    """The existing callers ask only "which names do not exist"; that answer must not change shape."""
    monkeypatch.setattr(packagecheck, "_fetch_exists", _slow)
    assert packagecheck.find_missing_packages(CASE, _config(tmp_path)) == []
