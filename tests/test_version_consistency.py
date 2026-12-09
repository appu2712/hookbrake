"""The version the package reports must match the version the build metadata ships.

The two drifted apart before 0.4.0 (pyproject said 0.3.2 while ``__version__`` said 0.3.1), so a built
wheel could disagree with ``hookbrake --version``. This pins them together.
"""

from __future__ import annotations

import re
from pathlib import Path

import hookbrake

_ROOT = Path(__file__).resolve().parents[1]


def _pyproject_version() -> str:
    text = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    assert match, "pyproject.toml has no version line"
    return match.group(1)


def test_package_version_matches_pyproject():
    assert hookbrake.__version__ == _pyproject_version()


def test_version_is_release_shaped():
    assert re.fullmatch(r"\d+\.\d+\.\d+", hookbrake.__version__), hookbrake.__version__
