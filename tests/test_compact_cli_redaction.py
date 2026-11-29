"""`hookbrake compact` prints text to stdout. Secrets in that text must be redacted whether or not --save-artifacts is used,
for both file and stdin input and for --json, the same as the hook and wrap paths. Config `redact_secrets = false` keeps the text as is."""
import io
import json
import sys
from pathlib import Path

import pytest

from hookbrake.cli import main

SECRET = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


def _log(tail_secret: bool = True) -> str:
    lines = ["Collecting package-%d" % i for i in range(600)]
    lines.append("FAILED tests/test_x.py::test_a - AssertionError")
    if tail_secret:
        lines.append("GITHUB_TOKEN=" + SECRET)
    return "\n".join(lines) + "\n"


def _run(monkeypatch, capsys, argv, stdin_text=None):
    if stdin_text is not None:
        class _In(io.StringIO):
            buffer = io.BytesIO(stdin_text.encode())
        monkeypatch.setattr(sys, "stdin", _In(stdin_text))
    assert main(argv) == 0
    return capsys.readouterr().out


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)


def test_file_input_without_artifacts_is_redacted(tmp_path, monkeypatch, capsys):
    p = tmp_path / "log.txt"; p.write_text(_log())
    out = _run(monkeypatch, capsys, ["compact", str(p)])
    assert SECRET not in out
    assert "FAILED tests/test_x.py::test_a" in out


def test_stdin_input_without_artifacts_is_redacted(monkeypatch, capsys):
    out = _run(monkeypatch, capsys, ["compact", "-"], _log())
    assert SECRET not in out


def test_json_output_is_redacted(tmp_path, monkeypatch, capsys):
    p = tmp_path / "log.txt"; p.write_text(_log())
    out = _run(monkeypatch, capsys, ["compact", str(p), "--json"])
    assert SECRET not in out and json.loads(out)["text"]


def test_short_output_is_redacted_too(monkeypatch, capsys):
    out = _run(monkeypatch, capsys, ["compact", "-"], "token=" + SECRET + "\n")
    assert SECRET not in out


def test_with_artifacts_still_redacted(tmp_path, monkeypatch, capsys):
    p = tmp_path / "log.txt"; p.write_text(_log())
    out = _run(monkeypatch, capsys, ["compact", str(p), "--save-artifacts"])
    assert SECRET not in out
    for f in (tmp_path / "home").rglob("*"):
        if f.is_file(): assert SECRET not in f.read_text(errors="ignore")


def test_redaction_off_in_config_keeps_text(tmp_path, monkeypatch, capsys):
    from unittest import mock
    from hookbrake import cli
    from hookbrake.config import HookBrakeConfig
    cfg = HookBrakeConfig(); object.__setattr__(cfg, "redact_secrets", False) if getattr(type(cfg), "__dataclass_params__", None) and type(cfg).__dataclass_params__.frozen else setattr(cfg, "redact_secrets", False)
    with mock.patch.object(cli, "load_config", return_value=cfg):
        out = _run(monkeypatch, capsys, ["compact", "-"], "token=" + SECRET + "\n")
    assert SECRET in out
