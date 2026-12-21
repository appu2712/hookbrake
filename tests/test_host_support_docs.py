"""One host list, and every copy of it checked.

HOST_SUPPORT in hookbrake/adapters.py is the list. The README table and docs/support-matrix.md are the copies a
person reads, and this file fails when either one disagrees with the list or with HarnessType - because the last time
two host lists disagreed, a supported host denied every call and the escape the deny message named did not exist in
the CLI.
"""

import re
from pathlib import Path

import pytest

from hookbrake.adapters import HOST_SUPPORT, HarnessType

ROOT = Path(__file__).resolve().parents[1]


def _first_column(path: Path, heading: str = "") -> list:
    """Host labels from the first markdown table column, after `heading` when one is given."""
    text = path.read_text(encoding="utf-8")
    if heading:
        start = text.index(heading)
        text = text[start:]
    labels = []
    for line in text.splitlines():
        if not line.startswith("|"):
            if labels:
                break
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if not cells or cells[0] in ("Tool", "Client") or set(cells[0]) <= set("-: "):
            continue
        labels.append(cells[0])
    return labels


def test_the_support_list_covers_every_harness():
    assert set(HOST_SUPPORT) == {h.value for h in HarnessType}, (
        "HOST_SUPPORT and HarnessType disagree: a host in one and not the other is a host nobody can disable")


def test_the_readme_table_lists_exactly_the_support_list():
    labels = _first_column(ROOT / "README.md", "## Supported tools")
    assert set(labels) == {row["label"] for row in HOST_SUPPORT.values()}, (
        f"README host table disagrees with HOST_SUPPORT: {sorted(labels)}")


def test_the_support_matrix_lists_exactly_the_support_list():
    labels = _first_column(ROOT / "docs" / "support-matrix.md")
    assert set(labels) == {row["label"] for row in HOST_SUPPORT.values()}, (
        f"docs/support-matrix.md disagrees with HOST_SUPPORT: {sorted(labels)}")


@pytest.mark.parametrize("host", sorted(HOST_SUPPORT))
def test_every_host_is_described_in_both_documents(host):
    """A row that silently disappears is how a user finds out by being surprised."""
    row = HOST_SUPPORT[host]
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    matrix = (ROOT / "docs" / "support-matrix.md").read_text(encoding="utf-8")
    for text, name in ((readme, "README.md"), (matrix, "docs/support-matrix.md")):
        line = next((l for l in text.splitlines() if l.startswith(f"| {row['label']} |")), "")
        assert line, f"{name} has no row for {row['label']}"
        if row["status"] == "warn-and-allow":
            assert "unguarded" in line, f"{name}: {row['label']} must say the call runs unguarded"
            assert "not a supported host" in line or "not supported" in line, (
                f"{name}: {row['label']} must say it is not a supported host")


def test_install_with_only_grok_does_not_also_install_claude(tmp_path, monkeypatch):
    """The named-flag check forgot grok: `install --grok` counted as "nothing selected" and added Claude too."""
    import json

    from hookbrake.cli import main

    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    monkeypatch.setenv("HOOKBRAKE_GROK_EXPERIMENTAL", "1")
    monkeypatch.chdir(tmp_path)
    assert main(["install", "--grok", "--json"]) == 0
    written = sorted(p.name for p in tmp_path.rglob("*") if p.is_file())
    assert "hooks" in written or any("grok" in str(p) for p in tmp_path.rglob("*")), written
    assert not (tmp_path / ".claude").exists(), "install --grok must not install the Claude hook"
