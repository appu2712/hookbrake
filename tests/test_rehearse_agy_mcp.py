"""The Antigravity rehearsal: a fake CLI for behaviour, the real binary only on request.

The rehearsal's whole value is that it establishes three separate facts without a provider call: registration and
removal leave unrelated configuration intact, a scoped permission rule is accepted while a session-only registration is
refused, and the CLI's own removal does not restore the original bytes. A fake binary proves the script's own logic; an
opt-in test runs the installed binary when the operator asks for it.
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKE = '''#!{python}
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
path = Path(os.environ["HOME"]) / ".gemini" / "config" / "mcp_config.json"
def load():
    if not path.exists():
        return {{"mcpServers": {{}}}}
    raw = path.read_text(encoding='utf-8')
    return json.loads(raw) if raw else {{"mcpServers": {{}}}}
def save(doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\\n")
if args == ["--version"]:
    print("{version}"); raise SystemExit(0)
if args[:2] == ["--settings", args[1]] if len(args) > 1 else False:
    if "mcpServers" in args[1]:
        print("error: mcpServers is not a valid settings key", file=sys.stderr); raise SystemExit(2)
    if '"mcp(hookbrake/hookbrake_ask)"' not in args[1]:
        print("error: unrecognised rule", file=sys.stderr); raise SystemExit(2)
    print("No MCP servers configured."); raise SystemExit(0)
if args[:2] == ["mcp", "list"]:
    doc = load()
    if not doc.get("mcpServers"):
        print("No MCP servers configured.")
    else:
        print("NAME       TYPE   STATUS   COMMAND/URL")
        for name, entry in doc["mcpServers"].items():
            print(f"{{name}}  stdio  enabled  {{entry.get('command','')}}")
    raise SystemExit(0)
if args[:2] == ["mcp", "add"]:
    rest = [a for a in args[2:]]
    env = {{}}
    while rest and rest[0] == "--env":
        key, _, value = rest[1].partition("="); env[key] = value; rest = rest[2:]
    if rest[:1] == ["--type"]:
        rest = rest[2:]
    name, command = rest[0], rest[1:]
    doc = load()
    if name in doc["mcpServers"]:
        print("error: already exists", file=sys.stderr); raise SystemExit(2)
    doc["mcpServers"][name] = {{"command": command[0], "args": command[1:], "env": env, "disabled": False}}
    save(doc); print(f'Added MCP server "{{name}}" (stdio)'); raise SystemExit(0)
if args[:2] == ["mcp", "remove"]:
    doc = load(); doc["mcpServers"].pop(args[2], None)
    # The real 1.5.32 CLI rewrites the file: an emptied config becomes a 23-byte empty document and an existing one is
    # reserialised. Reproducing that here is the point, so the restore step is what the test can trust.
    save(doc); print(f'Removed MCP server "{{args[2]}}"'); raise SystemExit(0)
print("unsupported invocation", file=sys.stderr); raise SystemExit(2)
'''

#: These drive the Antigravity host binary, which is a POSIX shell script in the tests. Windows cannot execute it
#: (WinError 193) and the real host binary is not on the runner, so the behaviour under test cannot be exercised there.
POSIX_HOST = pytest.mark.skipif(
    os.name == "nt",
    reason="drives a fake host binary written as a POSIX shell script; Windows cannot execute it and the real host "
           "binary is not present on the runner",
)



def load_module():
    spec = importlib.util.spec_from_file_location("rehearse_agy_mcp", ROOT / "tools" / "rehearse_agy_mcp.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def fake_agy(tmp_path):
    binary = tmp_path / "agy"
    binary.write_text(FAKE.format(python=sys.executable, version="1.5.32"))
    binary.chmod(0o755)
    return binary


@POSIX_HOST
def test_all_three_scenarios_register_verify_and_restore(fake_agy):
    module = load_module()
    for scenario in ("missing", "empty", "existing"):
        result = module.rehearsal(fake_agy, scenario)
        assert result["original_restored"] is True
        assert result["scoped_rule_validator_accepted"] is True
        assert result["session_registration_rejected"] is True
        assert result["cli_remove_byte_identical"] is False, "the CLI does not restore bytes; the rehearsal must say so"
        assert result["provider_attempts"] == 0 and result["live_account_changed"] is False


@POSIX_HOST
def test_only_allowlisted_offline_invocations_are_made(fake_agy, monkeypatch):
    module = load_module()
    seen = []
    real = subprocess.run

    def record(cmd, *a, **k):
        seen.append(list(cmd[1:]))
        return real(cmd, *a, **k)

    monkeypatch.setattr(module.subprocess, "run", record)
    module.rehearsal(fake_agy, "existing")
    for args in seen:
        assert args == ["--version"] or (len(args) >= 2 and args[0] == "mcp" and args[1] in ("list", "add", "remove")) \
            or (len(args) == 4 and args[0] == "--settings" and args[2:] == ["mcp", "list"]), args


@POSIX_HOST
def test_restore_is_byte_and_mode_exact_and_refuses_to_lie(tmp_path):
    module = load_module()
    path = tmp_path / "mcp_config.json"
    original = b'{"mcpServers": {}}\n'
    path.write_bytes(b"changed")
    module.restore_exact(path, original, 0o640)
    assert path.read_bytes() == original and path.stat().st_mode & 0o777 == 0o640
    module.restore_exact(path, None, 0o600)
    assert not path.exists()


def test_a_colliding_registration_is_refused_before_any_change(tmp_path):
    module = load_module()
    binary = tmp_path / "agy"
    binary.write_text(FAKE.format(python=sys.executable, version="1.5.32"))
    binary.chmod(0o755)
    home = tmp_path / "home"
    (home / ".gemini" / "config").mkdir(parents=True)
    (home / ".gemini" / "config" / "mcp_config.json").write_text('{"mcpServers": {"hookbrake": {}}}')
    with pytest.raises(RuntimeError, match="collides"):
        _run_with_home(module, binary, home)
    assert (home / ".gemini" / "config" / "mcp_config.json").read_text(encoding='utf-8') == '{"mcpServers": {"hookbrake": {}}}'


def _run_with_home(module, binary, home):
    """Drive the rehearsal against a pre-seeded home so the collision check is what fails, not the fixture."""
    import tempfile
    original = tempfile.TemporaryDirectory
    module.tempfile.TemporaryDirectory = lambda prefix="": _Seeded(home)
    try:
        return module.rehearsal(binary, "existing")
    finally:
        module.tempfile.TemporaryDirectory = original


class _Seeded:
    def __init__(self, home):
        self.home = Path(home)

    def __enter__(self):
        return self.home.parent

    def __exit__(self, *_):
        return False


@pytest.mark.skipif(os.environ.get("HB_AGY_REAL") != "1", reason="opt-in: runs the installed Antigravity CLI offline")
def test_the_installed_binary_agrees(tmp_path):
    binary = Path(os.environ.get("HB_AGY_BIN", str(Path.home() / ".local" / "bin" / "agy")))
    if not binary.exists():
        pytest.skip("no installed agy")
    module = load_module()
    for scenario in ("missing", "empty", "existing"):
        assert module.rehearsal(binary, scenario)["original_restored"] is True
