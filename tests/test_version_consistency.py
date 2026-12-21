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
    text = (_ROOT / "pyproject.toml").read_text(encoding='utf-8')
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M)
    assert match, "pyproject.toml has no version line"
    return match.group(1)


def test_package_version_matches_pyproject():
    assert hookbrake.__version__ == _pyproject_version()


def test_version_is_release_shaped():
    """A release version is X.Y.Z, and a development build is X.Y.Z.devN - nothing else.

    The suffix rule is the point: an invented suffix (a "-rc1" someone typed, a "+local" a build tool added, a
    hand-edited post-release) is what this catches, because the version a wheel reports is what a user quotes when they
    report a bug. A ".devN" marker is not invented - it is how a tree says it is not the published build, which is
    exactly what main needs to say between a release and the next one. Anything past that has to be added here on
    purpose. The test above still pins pyproject and __version__ together, which is the drift this file was written for.
    """
    assert re.fullmatch(r"\d+\.\d+\.\d+(\.dev\d+)?", hookbrake.__version__), hookbrake.__version__

    # And the marker is not a way to smuggle a published number past the rule: a dev build must be one.
    assert ".dev" not in hookbrake.__version__ or re.fullmatch(r"\d+\.\d+\.\d+\.dev\d+", hookbrake.__version__)
