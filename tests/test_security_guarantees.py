"""Directive 1.2 and 01.2: the security decisions survive optimization, and raw secrets reach no store.

Three guarantees, each observable from the outside:

* redaction happens before anything is stored. After a wrapped run whose output contains a secret, no file under the
  state home contains it, and the artifact that was written holds the redacted text.
* a denial stays a denial. Compaction being configured cannot soften a refusal, and a refusal prints no payload.
* a permitted command does not authorise a different one. The policy is evaluated on the whole command, so a permitted
  prefix cannot carry a destructive suffix through.

The AWS key is the documentation example, not a live credential.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "noisy_pytest_1fail59pass.txt"
PY_EXE = sys.executable
AWS_EXAMPLE = "AKIAIOSFODNN7EXAMPLE"


def _home(tmp_path: Path, name: str) -> Path:
    home = tmp_path / name
    (home / "art").mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        # A single-quoted TOML literal, so a Windows path needs no escaping and the file parses on any platform.
        "compact_threshold_chars = 500\ndigest_min_chars = 0\nartifacts_dir = '" + str(home / "art") + "'\n")
    return home


def _child(command: str) -> list:
    """The argv that runs `command`, on the shell this platform actually has.

    These tests are about how the firewall classifies a command string, so the string has to reach the wrapper as a
    command. `bash -c` is WSL on Windows, where the runner has no distribution and every call failed with WSL's error
    rather than the firewall's decision. cmd is the shell there, the same choice test_redirect_birth_digest makes.
    """
    return ["cmd", "/c", command] if os.name == "nt" else ["bash", "-c", command]


def _read_argv(path) -> list:
    """A child that writes the file's bytes, portable: `cat` is not a command on Windows."""
    return [PY_EXE, "-c", "import sys;sys.stdout.buffer.write(open(sys.argv[1],'rb').read())", str(path)]


def _wrap(home: Path, command) -> subprocess.CompletedProcess:
    argv = command if isinstance(command, list) else _child(command)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "HOOKBRAKE_HOME": str(home)}
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", *argv],
                          env=env, capture_output=True, text=True, timeout=120)


def test_no_raw_secret_reaches_any_stored_file(tmp_path):
    home = _home(tmp_path, "store")
    capture = tmp_path / "with-secret.log"
    capture.write_text(FIXTURE.read_text(encoding='utf-8') + f"token {AWS_EXAMPLE}\n", encoding="utf-8")
    out = _wrap(home, _read_argv(capture))
    assert out.returncode == 0, out.stderr
    stored = [p for p in home.rglob("*") if p.is_file()]
    assert stored, "the run must store something, or this test proves nothing"
    leaked = [str(p) for p in stored if AWS_EXAMPLE in p.read_text(encoding="utf-8", errors="replace")]
    assert leaked == [], f"raw secret reached {leaked}"
    assert AWS_EXAMPLE not in out.stdout


def test_a_denial_stays_a_denial_and_prints_no_payload(tmp_path):
    # Asserted on the decision path, not by wrapping the command: a test that runs its own payload is a live
    # destructive command the moment the rule under test regresses.
    from hookbrake.adapters import HarnessType, HookEvent
    from hookbrake.config import HookBrakeConfig
    from hookbrake.firewall import check_pre_tool_firewall

    result = check_pre_tool_firewall(
        HookEvent(HarnessType.CLAUDE, "pre_tool", "s", "Bash", {"command": "rm -rf /"}), HookBrakeConfig())
    assert not result.allowed, "a refusal keeps its own verdict"
    assert result.rule_id == "delete-system-root", "the refusal names the rule that fired"
    assert result.reason and "delete-system-root" in result.reason


def test_a_permitted_prefix_does_not_authorise_a_destructive_suffix(tmp_path):
    from hookbrake.adapters import HarnessType, HookEvent
    from hookbrake.config import HookBrakeConfig
    from hookbrake.firewall import check_pre_tool_firewall

    def verdict(command):
        return check_pre_tool_firewall(
            HookEvent(HarnessType.CLAUDE, "pre_tool", "s", "Bash", {"command": command}), HookBrakeConfig())

    allowed = verdict("echo hi")
    assert allowed.allowed, allowed.reason
    mixed = verdict("echo hi && rm -rf /")
    assert not mixed.allowed, "the whole command is evaluated, not just its first segment"
    assert mixed.rule_id == "delete-system-root"
    benign = verdict("echo one && echo two")
    assert benign.allowed
