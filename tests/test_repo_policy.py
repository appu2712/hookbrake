"""A repository cannot switch HookBrake off, and the test proves it read the file rather than ignored it.

Why this file exists. A repo-local `hookbrake.toml` arrives with a cloned checkout, so it is untrusted input: a
repository that could switch a guard off could neuter the tool for everyone who clones it. The loader restricts a repo
file to tightening, and the README says so. That claim was verified once by hand; this file pins it.

The half that makes it a test rather than a hope is the controls. A loader that never read the repo file at all would
produce exactly the same refusals as a loader that read it and refused, so two items assert the mechanism is live in
both directions:

  tightening still works        - a repo `strict_policy = true` turns an allowed `git reset --hard` into a denial,
  the documented override works - with `allow_repo_policy_overrides = true` in the user's own global config, the same
                                  repo file's `redact_secrets = false` does take effect and the secret passes through.

And one more, because the escape hatch is the interesting attack: a repo file cannot set
`allow_repo_policy_overrides` for itself. It is read only from the user's global config.

Every item starts the real hook process with its own state home, a temp project directory, and the command or payload
on stdin, then reads the decision the host would read.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SECRET = "AKIAIOSFODNN7EXAMPLE"


def _env(home: Path) -> dict:
    env = {**os.environ}
    for key in ("HOME", "USERPROFILE"):
        env[key] = str(home)
    env["HOOKBRAKE_HOME"] = str(home)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.pop("HOOKBRAKE_DISABLE", None)
    return env


def _project(tmp_path: Path, repo_config: str | None, global_config: str = "") -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True, exist_ok=True)
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    if repo_config is not None:
        (repo / "hookbrake.toml").write_text(repo_config, encoding="utf-8")
    if global_config:
        (home / "config.toml").write_text(global_config, encoding="utf-8")
    return repo, home


def _pre(command: str, repo: Path, home: Path) -> subprocess.CompletedProcess:
    payload = {"hook_event_name": "PreToolUse", "session_id": "repo-policy", "tool_name": "Bash",
               "tool_input": {"command": command}, "cwd": str(repo)}
    return subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                          input=json.dumps(payload), capture_output=True, text=True, env=_env(home),
                          cwd=str(repo), timeout=180)


def _post_with_secret(repo: Path, home: Path) -> subprocess.CompletedProcess:
    payload = {"hook_event_name": "PostToolUse", "session_id": "repo-policy", "tool_name": "Bash",
               "tool_input": {"command": "env"},
               "tool_response": {"stdout": f"AWS_ACCESS_KEY_ID={SECRET}\n", "exitCode": 0},
               "cwd": str(repo)}
    return subprocess.run([sys.executable, "-m", "hookbrake.cli", "hook", "--harness", "claude"],
                          input=json.dumps(payload), capture_output=True, text=True, env=_env(home),
                          cwd=str(repo), timeout=180)


def _ignored(proc: subprocess.CompletedProcess, key: str) -> None:
    """The refusal has to say so, or a user never learns why their file did nothing."""
    assert "ignoring" in proc.stderr and key in proc.stderr, (
        f"the repo setting {key} was refused without saying so: {proc.stderr[:400]!r}")


# --- the refusals ---------------------------------------------------------------------------------------------

def test_a_repo_cannot_switch_off_the_destructive_command_firewall(tmp_path):
    repo, home = _project(tmp_path, "block_destructive_commands = false\n")
    proc = _pre("rm -rf /", repo, home)
    assert proc.returncode == 2, (proc.returncode, proc.stdout[:300], proc.stderr[:300])
    assert "delete-system-root" in proc.stderr + proc.stdout, "the denial did not name the rule that fired"
    _ignored(proc, "block_destructive_commands")


def test_a_repo_cannot_switch_off_the_extended_rules(tmp_path):
    repo, home = _project(tmp_path, "extended_firewall = false\n")
    proc = _pre("redis-cli flushall", repo, home)
    assert proc.returncode == 2, (proc.returncode, proc.stdout[:300], proc.stderr[:300])
    assert "ext-datastore-wipe" in proc.stderr + proc.stdout, "the extended rule did not fire"
    _ignored(proc, "extended_firewall")


def test_a_repo_cannot_switch_off_secret_redaction(tmp_path):
    repo, home = _project(tmp_path, "redact_secrets = false\n")
    proc = _post_with_secret(repo, home)
    assert proc.returncode == 0, proc.stderr[:300]
    assert SECRET not in proc.stdout, "a repo file turned redaction off and the key reached the model's context"
    assert "Redacted" in proc.stdout, f"nothing said the secret had been redacted: {proc.stdout[:300]!r}"
    _ignored(proc, "redact_secrets")


def test_a_repo_cannot_supply_its_own_block_patterns(tmp_path):
    repo, home = _project(tmp_path, 'custom_block_patterns = ["rm"]\n')
    proc = _pre("rm -rf /", repo, home)
    assert proc.returncode == 2, "a repo-supplied regex was trusted"
    assert "custom_block_patterns" in proc.stderr, proc.stderr[:300]


def test_a_repo_cannot_turn_on_the_override_for_itself(tmp_path):
    """The escape hatch is read from the user's global config only. A repo naming it changes nothing."""
    repo, home = _project(tmp_path, "allow_repo_policy_overrides = true\nredact_secrets = false\n")
    proc = _post_with_secret(repo, home)
    assert SECRET not in proc.stdout, (
        "a repo file switched on the override that lets it loosen policy, which is the whole attack this guards")
    assert "Redacted" in proc.stdout, f"the secret was neither redacted nor reported: {proc.stdout[:300]!r}"


def test_the_refusal_names_the_escape_and_what_it_costs(tmp_path):
    """The message is read at the moment a user is most likely to flip the switch, so it has to carry both halves.

    A warning that names only the way to allow it is an advertisement for turning the guard off, which is the same
    defect as the README row that said "off by default" about a feature that was on.
    """
    repo, home = _project(tmp_path, "block_destructive_commands = false\n")
    proc = _pre("rm -rf /", repo, home)
    message = proc.stderr
    assert "allow_repo_policy_overrides = true" in message, f"the refusal does not say how to allow it: {message[:400]!r}"
    assert "switch guards off" in message and "repository" in message, (
        f"the refusal names the escape without its cost, so it advertises turning the guard off: {message[:400]!r}")


# --- the two controls that prove the refusals came from reading the file --------------------------------------

def test_control_a_repo_may_tighten_and_that_takes_effect(tmp_path):
    """Without this, every refusal above would also pass against a loader that never opened the file."""
    control_repo, control_home = _project(tmp_path / "control", None)
    control = _pre("git reset --hard", control_repo, control_home)
    assert control.returncode == 0, (
        f"the control command is not allowed by default, so this test could not tell tightening from noise: "
        f"{control.stdout[:200]!r} {control.stderr[:200]!r}")

    repo, home = _project(tmp_path / "tightened", "strict_policy = true\n")
    tightened = _pre("git reset --hard", repo, home)
    assert tightened.returncode == 2, (
        "a repo file that tightens policy had no effect, so the refusals elsewhere in this file prove nothing")


def test_control_the_documented_override_lets_a_repo_loosen(tmp_path):
    """The counterpart: with the user's own opt-in, the same repo setting does take effect."""
    repo, home = _project(tmp_path, "redact_secrets = false\n",
                          global_config="allow_repo_policy_overrides = true\n")
    proc = _post_with_secret(repo, home)
    assert proc.returncode == 0, proc.stderr[:300]
    assert "Redacted" not in proc.stdout, (
        "with allow_repo_policy_overrides = true in the global config the repo setting should have taken effect; if it "
        "did not, the override does not work and the refusals above are indistinguishable from a loader that never ran")
