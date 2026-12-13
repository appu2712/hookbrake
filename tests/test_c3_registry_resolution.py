"""Audit finding C3, widened: an index configured in a file is still not the public registry.

The original C3 fix looked at the command line and at environment assignments. The directive's section 5 asks for
inherited configuration too: pip.conf, .npmrc, scoped registries and the precedence between them. A package that
resolves against any of those is not PyPI's or npm's to answer for, so the existence check must decline rather than
report a private package as missing.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import packagecheck as pc  # noqa: E402


@pytest.fixture()
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("PIP_CONFIG_FILE", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("npm_config_userconfig", raising=False)
    monkeypatch.delenv("NPM_CONFIG_USERCONFIG", raising=False)
    return h


def test_pip_conf_is_read(home):
    (home / ".pip").mkdir()
    (home / ".pip" / "pip.conf").write_text("[global]\nindex-url = https://pypi.internal.example/simple\n")
    srcs = pc.configured_index_sources()
    assert any("pypi.internal.example" in s for s in srcs)


def test_pip_config_file_overrides_the_default_location(home, tmp_path, monkeypatch):
    elsewhere = tmp_path / "custom.conf"
    elsewhere.write_text("[global]\nextra-index-url = https://extra.internal.example/simple\n")
    monkeypatch.setenv("PIP_CONFIG_FILE", str(elsewhere))
    assert any("extra.internal.example" in s for s in pc.configured_index_sources())


def test_npmrc_project_then_user_in_precedence_order(home, tmp_path):
    (home / ".npmrc").write_text("registry=https://user.internal.example/\n")
    project = tmp_path / "proj"
    project.mkdir()
    (project / ".npmrc").write_text("registry=https://project.internal.example/\n")
    srcs = pc.configured_index_sources(str(project))
    assert "project.internal.example" in srcs[0], f"project .npmrc must be read first: {srcs}"
    assert any("user.internal.example" in s for s in srcs[1:])


def test_scoped_registries_are_read(home):
    (home / ".npmrc").write_text("@acme:registry=https://acme.internal.example/\n")
    assert any("@acme:registry" in s for s in pc.configured_index_sources())


def test_comments_and_unrelated_keys_are_ignored(home):
    (home / ".npmrc").write_text("# registry=https://nope.example/\nstrict-ssl=true\n")
    assert pc.configured_index_sources() == []


def test_no_configured_index_means_no_decline(home):
    assert pc.configured_index_sources() == []


def test_a_configured_index_means_no_public_lookup(home, monkeypatch, tmp_path):
    """The check must decline, not ask PyPI about a name that belongs to an internal index."""
    (home / ".pip").mkdir()
    (home / ".pip" / "pip.conf").write_text("[global]\nindex-url = https://pypi.internal.example/simple\n")

    def _boom(*a, **k):
        raise AssertionError("the package check queried the public registry for a privately indexed name")

    monkeypatch.setattr(pc, "_fetch_exists", _boom)
    from hookbrake.config import HookBrakeConfig

    assert pc.find_missing_packages("pip install internal-billing-lib", HookBrakeConfig(), cwd=str(tmp_path)) == []


def test_the_firewall_warns_unverifiable_for_an_inherited_index(home, monkeypatch, tmp_path):
    (home / ".npmrc").write_text("registry=https://npm.internal.example/\n")

    def _boom(*a, **k):
        raise AssertionError("public lookup attempted")

    monkeypatch.setattr(pc, "_fetch_exists", _boom)
    monkeypatch.chdir(tmp_path)
    from hookbrake import firewall
    from hookbrake.config import HookBrakeConfig

    cfg = HookBrakeConfig()
    cfg.package_check = True
    res = firewall._package_result("npm install internal-ui-kit", cfg)
    assert res is not None and res.action == "warn"
    assert res.rule_id == "package-unverifiable-source"
    assert "npm.internal.example" in res.reason
