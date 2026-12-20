"""A path in a config file is a path, whichever platform wrote it.

The defect found on CI: a Windows path in a double-quoted TOML string is invalid TOML, so the file failed to parse and
the message said only "malformed config". That happens on Linux too when a Windows path arrives from a shared config,
a dotfile in a repository, or a copy from another machine, so the fix is about the value, not the platform.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from hookbrake import config


def _write(tmp_path: Path, line: str) -> Path:
    p = tmp_path / "config.toml"
    p.write_text(line + "\n", encoding="utf-8")
    return p


def test_a_windows_path_in_a_literal_string_parses_on_any_platform(tmp_path):
    path = _write(tmp_path, "artifacts_dir = 'C:\\Users\\me\\art'")
    data = config._read_toml_file(path)
    assert data.get("artifacts_dir") == "C:\\Users\\me\\art"


def test_an_unescaped_windows_path_in_a_double_quoted_string_is_refused_with_a_hint(tmp_path):
    path = _write(tmp_path, 'artifacts_dir = "C:\\Users\\me\\art"')
    with pytest.raises(config.ConfigError) as exc:
        config._read_toml_file(path)
    message = str(exc.value)
    assert "malformed" in message or "invalid" in message
    assert "single quotes" in message or "escaped" in message, message
