"""HB-18: the evidence a release points at has to be in the repository and agree with the code.

The finding was that nothing in the tree said what was independently verified at which version, so the tracked
install artifacts were the only thing a reader could check - and they were wrong: `plugin.json` said 0.5.3 while
the package was 0.6.0, and the plugin's `hooks.json` named an absolute interpreter path with an inline sys.path fix
from an older installer generation instead of the launcher the installer writes today.

These tests keep the evidence and the code in step: the version in one place, the tracked artifacts equal to what
install would write, and every test the evidence document cites actually existing.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from hookbrake import __version__, installer

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / ".agents" / "plugins" / "hookbrake"
EVIDENCE = ROOT / "docs" / "audit" / "release-evidence.md"


def test_the_version_is_one_number():
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    declared = re.search(r'^version = "([^"]+)"', pyproject, re.M)
    assert declared, "pyproject.toml no longer declares a version"
    assert declared.group(1) == __version__, f"pyproject says {declared.group(1)}, the package says {__version__}"


def test_the_tracked_plugin_manifest_is_what_install_writes():
    tracked = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
    assert tracked == installer._plugin_manifest(), "the tracked plugin manifest is not what install writes today"
    assert tracked["version"] == __version__


def test_the_tracked_plugin_hooks_are_what_install_writes():
    tracked = json.loads((PLUGIN / "hooks.json").read_text(encoding="utf-8"))
    assert tracked == installer._plugin_hooks(), "the tracked plugin hooks are not what install writes today"


def test_the_evidence_document_names_this_version():
    text = EVIDENCE.read_text(encoding="utf-8")
    assert __version__ in text, f"the evidence document does not name {__version__}"


def test_the_evidence_document_says_what_is_not_established():
    text = EVIDENCE.read_text(encoding="utf-8")
    assert "## What is not established" in text
    # The three limits a reader would otherwise assume away.
    for claim in ("No host has been shown to enforce a decision", "Windows is not measured", "not claimed"):
        assert claim in text, f"the evidence document no longer states: {claim}"


def _cited_tests() -> list[str]:
    text = EVIDENCE.read_text(encoding="utf-8")
    return sorted(set(re.findall(r"tests/test_[a-z0-9_]+\.py::[a-z0-9_]+", text)))


def test_every_test_the_evidence_cites_exists():
    """A citation to a test that does not exist is the cheapest kind of false evidence."""
    cited = _cited_tests()
    for reference in cited:
        path, name = reference.split("::")
        source = (ROOT / path).read_text(encoding="utf-8")
        assert f"def {name}(" in source, f"{reference} is cited but not defined"
