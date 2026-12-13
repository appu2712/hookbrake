"""Section 5's closing check: every documented command exists, parses and can explain itself.

A feature that is wired to nothing, or a command whose help crashes, is not a feature. This walks the parser's own
subcommand list rather than a hand-written one, so a command added later is covered without editing the test, and it
runs each command's `--help` through the real entry point.
"""
from __future__ import annotations

import io
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import cli  # noqa: E402


def _subcommands() -> list:
    parser = cli.build_parser()
    for action in parser._actions:  # noqa: SLF001 - the parser is the source of truth for its own surface
        if action.__class__.__name__ == "_SubParsersAction":
            return sorted(action.choices)
    return []


def test_the_parser_exposes_its_commands():
    names = _subcommands()
    assert len(names) >= 20, f"only {len(names)} commands found: {names}"


@pytest.mark.parametrize("name", _subcommands())
def test_every_command_has_working_help(name):
    out = io.StringIO()
    with redirect_stdout(out):
        with pytest.raises(SystemExit) as exc:
            cli.main([name, "--help"])
    assert exc.value.code == 0, f"{name} --help exited {exc.value.code}"
    assert name in out.getvalue() or "usage" in out.getvalue().lower()


def test_the_top_level_help_lists_every_command():
    out = io.StringIO()
    with redirect_stdout(out):
        with pytest.raises(SystemExit) as exc:
            cli.main(["--help"])
    assert exc.value.code == 0
    text = out.getvalue()
    missing = [n for n in _subcommands() if n not in text]
    assert not missing, f"commands missing from the top-level help: {missing}"


def test_an_unknown_command_is_refused_rather_than_ignored():
    with redirect_stdout(io.StringIO()):
        with pytest.raises(SystemExit) as exc:
            cli.main(["definitely-not-a-command"])
    assert exc.value.code != 0
