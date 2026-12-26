"""`hookbrake shim exec`: the entry point a shim script calls, driven directly.

Every shimmed shell reaches the guard through this command, and until now no test named it: the shim was exercised end
to end through `shim run`, so the matrix could not tell "untested" from "tested but never named". These tests drive the
command itself, the way a shim script does, with a real shell path passed explicitly so the test does not depend on
what is installed.
"""
from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from hookbrake import cli, shim

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="the shim's shell classification is POSIX-shaped")


def _fake_shell(tmp_path: Path) -> Path:
    """A shell that does what it is told: it records its argv and exits 0."""
    marker = tmp_path / "ran.txt"
    path = tmp_path / "fake-shell"
    path.write_text(f"#!{sys.executable}\nimport sys, pathlib\n"
                    f"pathlib.Path({str(marker)!r}).write_text(' '.join(sys.argv[1:]))\n"
                    "sys.exit(0)\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _exec(argv, home: Path):
    return cli.main(["shim", "exec"] + argv)


@POSIX_ONLY
def test_a_benign_command_runs_the_real_shell(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hb"))
    real = _fake_shell(tmp_path)

    code = _exec(["--as", "bash", "--real", str(real), "--", "-c", "echo hello"], tmp_path)

    assert code == 0
    assert (tmp_path / "ran.txt").read_text() == "-c echo hello"


@POSIX_ONLY
def test_a_dangerous_command_is_refused_and_the_shell_does_not_run(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hb"))
    real = _fake_shell(tmp_path)

    code = _exec(["--as", "bash", "--real", str(real), "--", "-c", "rm -rf /"], tmp_path)

    assert code != 0
    assert not (tmp_path / "ran.txt").exists(), "the real shell ran a command the firewall refuses"


@POSIX_ONLY
def test_the_session_record_names_the_decision(tmp_path, monkeypatch):
    home = tmp_path / "hb"
    home.mkdir()
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    directory = shim.session_dir(home, "manual")
    directory.mkdir(parents=True, exist_ok=True)
    real = _fake_shell(tmp_path)

    _exec(["--as", "bash", "--dir", str(directory), "--real", str(real), "--", "-c", "rm -rf /"], tmp_path)

    records = list(directory.glob("*"))
    assert records, "the shim wrote no record of what it handled"
    text = "\n".join(p.read_text(errors="replace") for p in records if p.is_file())
    assert "deny" in text or "guard" in text


@POSIX_ONLY
def test_a_shell_that_cannot_be_found_is_reported_not_crashed(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hb"))

    code = _exec(["--as", "no-such-shell-anywhere", "--real", "", "--", "-c", "true"], tmp_path)

    assert code == 126
