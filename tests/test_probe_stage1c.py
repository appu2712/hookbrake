"""Tests for A2's preconditions: the written config has the documented shape, and our server starts under it.

These are the two ways the A2 result could be ours rather than the host's, so both are checked before any session is
spent: the file must parse back as an env object, and the server must answer a handshake with exactly that environment.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest
from conftest import same_path  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("probe_stage1c", ROOT / "tools" / "probe_stage1c.py")
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
b1 = probe.b1


def write(tmp_path, cfg):
    p = tmp_path / "mcp_config.json"
    p.write_text(json.dumps(cfg))
    return p


def test_the_documented_shape_parses_back(tmp_path):
    server = probe.assert_config_shape(write(tmp_path, b1.config_with_env("/usr/bin/python", Path("/src"),
                                                                         Path("/home/probe"))))
    assert same_path("/src", server["env"]["PYTHONPATH"]), server["env"]  # "\src" on Windows, same path
    assert "--env" not in server["args"]


def test_env_hidden_inside_args_is_refused(tmp_path):
    cfg = {"mcpServers": {"hookbrake": {"command": "/usr/bin/python",
                                        "args": ["-m", "hookbrake.cli", "mcp", "--env", "PYTHONPATH=/src"]}}}
    with pytest.raises(SystemExit, match="no top-level env object"):
        probe.assert_config_shape(write(tmp_path, cfg))


def test_env_object_with_a_stray_flag_in_args_is_refused(tmp_path):
    cfg = {"mcpServers": {"hookbrake": {"command": "/usr/bin/python",
                                        "args": ["-m", "hookbrake.cli", "mcp", "--env", "X=1"],
                                        "env": {"PYTHONPATH": "/src"}}}}
    with pytest.raises(SystemExit, match="still carries --env inside args"):
        probe.assert_config_shape(write(tmp_path, cfg))


def test_a_missing_entry_is_refused(tmp_path):
    with pytest.raises(SystemExit, match="no hookbrake entry"):
        probe.assert_config_shape(write(tmp_path, {"mcpServers": {}}))


def test_our_server_starts_under_the_env_the_host_would_give_it():
    server = b1.config_with_env(sys.executable, ROOT / "src", Path("/tmp/hb-preflight-home"))
    result = probe.preflight_server(server)
    assert result["ok"], result
    assert set(result["tools"]) == set(probe.s1.OUR_TOOLS)
