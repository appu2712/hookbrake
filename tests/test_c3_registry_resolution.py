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
    # Windows resolves "~" from USERPROFILE (with HOMEDRIVE/HOMEPATH), not HOME, so a fixture that only set HOME left
    # the tests reading the runner's real profile. APPDATA and PROGRAMDATA are cleared for the same reason: they are
    # where pip's pip.ini lives there, and a runner that has one would answer for the fixture.
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.setenv("HOMEDRIVE", str(h.drive or "C:"))
    monkeypatch.setenv("HOMEPATH", str(h)[len(h.drive):] if h.drive else str(h))
    for name in ("APPDATA", "PROGRAMDATA"):
        monkeypatch.delenv(name, raising=False)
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


def test_a_windows_pip_ini_is_read_where_pip_puts_it(tmp_path, monkeypatch):
    """pip reads %APPDATA%\\pip\\pip.ini on Windows, not ~/.pip/pip.conf.

    The product read only the POSIX locations, so a Windows user with a private index configured the documented way was
    treated as having none, and the existence check asked the public registry about a name it cannot resolve.
    """
    appdata = tmp_path / "AppData" / "Roaming"
    (appdata / "pip").mkdir(parents=True)
    (appdata / "pip" / "pip.ini").write_text("[global]\nindex-url = https://pypi.internal.example/simple\n",
                                             encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.delenv("PIP_CONFIG_FILE", raising=False)
    sources = pc.configured_index_sources()
    assert any("pypi.internal.example" in s for s in sources), sources


def test_a_windows_npm_builtin_config_is_read(tmp_path, monkeypatch):
    appdata = tmp_path / "AppData" / "Roaming"
    (appdata / "npm" / "etc").mkdir(parents=True)
    (appdata / "npm" / "etc" / "npmrc").write_text("registry=https://npm.internal.example/\n", encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.delenv("npm_config_userconfig", raising=False)
    monkeypatch.delenv("NPM_CONFIG_USERCONFIG", raising=False)
    sources = pc.configured_index_sources()
    assert any("npm.internal.example" in s for s in sources), sources


# --- npm typosquat parity: npx runs a package that is not installed -------------------------------------------

@pytest.mark.parametrize("cmd,name", [
    ("npm install lodahs", "lodahs"),
    ("npm i lodahs", "lodahs"),
    ("npm add lodahs", "lodahs"),
    ("pnpm install lodahs", "lodahs"),
    ("yarn add lodahs", "lodahs"),
    ("npx lodahs", "lodahs"),
    ("npx --yes lodahs", "lodahs"),
    ("npx lodahs@1.2.3", "lodahs"),
    ("npx -p lodahs somebin", "lodahs"),
    ("npx --package lodahs somebin", "lodahs"),
    ("npx --yes --package=lodahs somebin", "lodahs"),   # the command after it is not a package
    ("npx @scope/pkg", "@scope/pkg"),
])
def test_npx_is_checked_like_an_install(cmd, name):
    """npx downloads and runs a package that is not installed, so it carries the same risk as `npm install`.

    It was the one hole on the npm side: `pip install requeusts` warned and `npx some-random-cli` did not.
    """
    got = [n for eco, n in pc.extract_install_targets(cmd) if eco == "npm"]
    assert got == ([name] if name else []), f"{cmd!r} -> {got!r}"


def test_npx_with_only_flags_names_nothing():
    assert pc.extract_install_targets("npx --yes") == []
    assert pc.extract_install_targets("npx") == []


def test_a_local_binary_through_npx_is_not_a_registry_name():
    """`npx ./script.js` and `npx --no-install tsc` are not installs to check."""
    assert pc.extract_install_targets("npx ./script.js") == []
    assert pc.extract_install_targets("npx --no-install tsc") == [("npm", "tsc")]  # a real name, so it resolves
