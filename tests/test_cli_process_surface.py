"""The command-line surface, driven as a process: what a person types and what the host's installer writes.

Why this file exists. `hookbrake --version`, `doctor`, `features list`, `install`, `uninstall` and `disable` are the
commands a person and a host's installer actually run, and most of the suite reached them by calling `cli.main()`
in-process or by calling the module behind them. An argument parser that changes shape, a subcommand that stops being
registered, or an installer that writes a file nobody reads is invisible to those tests: the function still returns
what it always returned, and only the process's stdout, exit status and files on disk are wrong.

Every item here starts the process with a HOME of its own, so nothing touches the machine running the suite, and reads
what the process left behind. The installer round trips are asserted from the host's own file, not from the installer's
return value: "installed" in a JSON report is a claim, and the file is the fact.

One defect was found by writing this file: `install --antigravity --uninstall --json` reported
`"antigravity_plugin_index": "installed"` after removing the index file, because both the add and the remove path in
`_upsert_plugins_index` fell through to the same return. The round trip below therefore asserts the report as well as
the files: after an uninstall, no key may say "installed". The assertion was written first and watched failing on the
build that had the bug, with only the index key named in the failure.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOSTS = ("claude", "gemini", "cursor", "antigravity", "codex")

# Where each host's installer writes, relative to HOME for the settings-file hosts and to the project for the
# project-level hosts. Written out here rather than read from the installer: the point is that the file the vendor
# reads is the file the process wrote.
SETTINGS_FILE = {
    "claude": ("home", Path(".claude") / "settings.json"),
    "gemini": ("home", Path(".gemini") / "settings.json"),
    "cursor": ("home", Path(".cursor") / "hooks.json"),
    "antigravity": ("project", Path(".agents") / "hooks.json"),
    "codex": ("project", Path(".codex") / "hooks.json"),
}


def _env(home: Path, extra: dict | None = None) -> dict:
    env = {**os.environ}
    for key in ("HOME", "USERPROFILE"):
        env[key] = str(home)
    env["HOOKBRAKE_HOME"] = str(home)
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env.pop("HOOKBRAKE_GROK_EXPERIMENTAL", None)
    env.pop("HOOKBRAKE_DISABLE", None)
    env.update(extra or {})
    return env


def _run(args, home: Path, project: Path | None = None, stdin: str | None = None, extra_env: dict | None = None):
    home.mkdir(parents=True, exist_ok=True)
    project = project or home
    project.mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        [sys.executable, "-m", "hookbrake.cli", *args], input=stdin, capture_output=True, text=True,
        env=_env(home, extra_env), cwd=str(project), timeout=180,
    )


def _no_traceback(proc, what: str) -> None:
    assert "Traceback (most recent call last)" not in proc.stderr, f"{what} crashed: {proc.stderr[-800:]}"


# --- the version ----------------------------------------------------------------------------------------------

def test_version_comes_from_the_process_and_matches_the_build(tmp_path):
    home = tmp_path / "home"
    proc = _run(["--version"], home)
    assert proc.returncode == 0, proc.stderr
    _no_traceback(proc, "hookbrake --version")

    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 1, f"--version printed {len(lines)} lines, so a script parsing it gets more than a version: {lines}"
    match = re.fullmatch(r"hookbrake (\S+)", lines[0])
    assert match, f"--version printed {lines[0]!r}, not `hookbrake <version>`"

    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    declared = re.search(r'^version\s*=\s*"([^"]+)"', text, re.M).group(1)
    assert match.group(1) == declared, f"the process says {match.group(1)}, pyproject says {declared}"


# --- doctor ---------------------------------------------------------------------------------------------------

def test_doctor_json_names_every_host(tmp_path):
    home = tmp_path / "home"
    proc = _run(["doctor", "--json"], home)
    assert proc.returncode == 0, proc.stderr
    _no_traceback(proc, "doctor --json")
    report = json.loads(proc.stdout)
    assert isinstance(report, list) and report, f"doctor --json printed {type(report).__name__}, not a list of checks"

    for row in report:
        assert set(row) >= {"check", "status", "detail"}, f"a doctor row is missing a field: {row}"
        assert isinstance(row["status"], str) and row["status"], row

    names = " ".join(str(row["check"]).lower() for row in report)
    missing = [host for host in HOSTS if host not in names]
    assert not missing, f"doctor reports nothing about {missing}; its rows are {[r['check'] for r in report]}"


def test_doctor_text_runs_on_a_machine_with_no_setup(tmp_path):
    home = tmp_path / "home"
    proc = _run(["doctor"], home)
    assert proc.returncode == 0, proc.stderr
    _no_traceback(proc, "doctor")
    assert proc.stdout.strip(), "doctor printed nothing at all"


# --- features -------------------------------------------------------------------------------------------------

def test_features_list_shows_every_registered_feature(tmp_path):
    from hookbrake.features import FEATURES

    home = tmp_path / "home"
    proc = _run(["features", "list"], home)
    assert proc.returncode == 0, proc.stderr
    _no_traceback(proc, "features list")

    out = proc.stdout.lower()
    missing = [name for name in FEATURES if name.lower() not in out]
    assert not missing, (
        f"features list omits {missing}, which are registered and switchable; a feature nobody can see is a feature "
        f"nobody can turn off")


# --- install and uninstall, per host --------------------------------------------------------------------------

@pytest.mark.parametrize("host", HOSTS)
def test_install_then_uninstall_round_trips_through_the_process(tmp_path, host):
    home, project = tmp_path / "home", tmp_path / "project"
    where, rel = SETTINGS_FILE[host]
    target = (home if where == "home" else project) / rel

    installed = _run(["install", f"--{host}", "--json"], home, project)
    assert installed.returncode == 0, installed.stderr
    _no_traceback(installed, f"install --{host}")
    assert target.exists(), f"install --{host} reported success but wrote no {rel}"
    body = target.read_text(encoding="utf-8")
    assert "hookbrake" in body.lower(), f"{rel} has no HookBrake entry: {body[:300]}"
    assert f"hook --harness {host}" in body, (
        f"{rel} does not run the hook for {host}, so the host would call the wrong adapter or nothing: {body[:400]}")

    removed = _run(["install", f"--{host}", "--uninstall", "--json"], home, project)
    assert removed.returncode == 0, removed.stderr
    _no_traceback(removed, f"install --{host} --uninstall")

    # The report is what a user reads to decide whether it worked, so every key it prints has to describe what
    # happened. A key that says "installed" after a removal is worse than no key at all: it is the one sentence
    # nobody goes back to check.
    report = json.loads(removed.stdout)
    still_installed = sorted(k for k, v in report.items() if v == "installed")
    assert not still_installed, (
        f"uninstall for {host} reports {still_installed} as installed after removing it: {json.dumps(report)}")
    after = target.read_text(encoding="utf-8") if target.exists() else "{}"
    assert "hookbrake" not in after.lower(), f"uninstall left a HookBrake entry in {rel}: {after[:300]}"
    assert f"hook --harness {host}" not in after, f"uninstall left the {host} command behind in {rel}"


def test_installing_for_one_host_keeps_a_foreign_hook_and_uninstall_returns_it_intact(tmp_path):
    home, project = tmp_path / "home", tmp_path / "project"
    target = home / ".claude" / "settings.json"
    target.parent.mkdir(parents=True)
    foreign = {"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": "other-guard"}]}]}}
    target.write_text(json.dumps(foreign, indent=2), encoding="utf-8")

    _run(["install", "--claude", "--json"], home, project)
    with_ours = json.loads(target.read_text(encoding="utf-8"))
    assert "other-guard" in json.dumps(with_ours), "installing removed another tool's hook"
    assert "hookbrake" in json.dumps(with_ours).lower()

    _run(["install", "--claude", "--uninstall", "--json"], home, project)
    after = json.loads(target.read_text(encoding="utf-8"))
    assert after == foreign, f"uninstall did not restore the file it found: {json.dumps(after)[:400]}"


def test_the_grok_installer_refuses_without_the_experimental_flag_and_writes_with_it(tmp_path):
    home, project = tmp_path / "home", tmp_path / "project"
    hook_file = project / ".grok" / "hooks"

    refused = _run(["install", "--grok", "--json"], home, project)
    assert refused.returncode == 0, refused.stderr
    assert not hook_file.exists(), "the experimental adapter wrote its config without the opt-in"
    assert "experimental" in refused.stdout.lower(), f"the refusal does not say why: {refused.stdout[:300]}"

    written = _run(["install", "--grok", "--json"], home, project, extra_env={"HOOKBRAKE_GROK_EXPERIMENTAL": "1"})
    assert written.returncode == 0, written.stderr
    assert hook_file.exists(), "the opt-in did not write the Grok hook file"
    body = hook_file.read_text(encoding="utf-8")
    assert "hook --harness grok" in body, f"the Grok hook file does not run the Grok adapter: {body[:300]}"


# --- disable, end to end --------------------------------------------------------------------------------------

def test_disable_stops_the_guard_and_enable_brings_it_back(tmp_path):
    """The escape hatch the deny message tells a user to run, checked by running it and then calling the hook."""
    home = tmp_path / "home"
    deny = json.dumps({"hook_event_name": "PreToolUse", "session_id": "dis", "tool_name": "Bash",
                       "tool_input": {"command": "rm -rf /"}, "cwd": "."})

    blocked = _run(["hook", "--harness", "claude"], home, stdin=deny)
    assert blocked.returncode == 2, (blocked.returncode, blocked.stdout[:200], blocked.stderr[:200])

    off = _run(["disable", "--host", "claude"], home)
    assert off.returncode == 0, off.stderr
    assert "off" in off.stdout.lower() and "claude" in off.stdout, f"disable said nothing useful: {off.stdout!r}"

    allowed = _run(["hook", "--harness", "claude"], home, stdin=deny)
    assert allowed.returncode != 2, (
        f"`disable --host claude` did not stop the guard: the same call still exits {allowed.returncode}; "
        f"stdout={allowed.stdout[:200]!r}")

    on = _run(["enable", "--host", "claude"], home)
    assert on.returncode == 0, on.stderr
    again = _run(["hook", "--harness", "claude"], home, stdin=deny)
    assert again.returncode == 2, "`enable --host claude` did not bring the guard back"


# --- the error paths ------------------------------------------------------------------------------------------

def test_an_unknown_host_is_refused_and_the_message_lists_the_real_ones(tmp_path):
    home = tmp_path / "home"
    proc = _run(["hook", "--harness", "nope"], home, stdin="{}")
    assert proc.returncode == 2, (proc.returncode, proc.stdout[:200])
    _no_traceback(proc, "hook --harness nope")
    assert not proc.stdout.strip(), f"a refused host still wrote to stdout, which a host would parse: {proc.stdout[:200]!r}"
    for host in ("claude", "codex", "gemini", "cursor", "antigravity"):
        assert host in proc.stderr, f"the refusal does not name {host} as a valid choice: {proc.stderr[:400]}"


def test_an_unknown_flag_is_refused_without_a_traceback(tmp_path):
    home = tmp_path / "home"
    proc = _run(["--nope"], home)
    assert proc.returncode == 2, (proc.returncode, proc.stdout[:200])
    _no_traceback(proc, "an unknown flag")
    assert "usage" in proc.stderr.lower(), proc.stderr[:300]
    assert not proc.stdout.strip(), "an unknown flag wrote to stdout"


def test_disable_without_a_host_is_refused(tmp_path):
    home = tmp_path / "home"
    proc = _run(["disable"], home)
    assert proc.returncode == 2, (proc.returncode, proc.stdout[:200])
    _no_traceback(proc, "disable with no host")
    assert "--host" in proc.stderr, proc.stderr[:300]


def test_a_hook_call_with_no_stdin_does_not_crash(tmp_path):
    home = tmp_path / "home"
    proc = _run(["hook", "--harness", "claude"], home, stdin="")
    _no_traceback(proc, "hook with no stdin")
    assert proc.returncode in (0, 2), (
        f"an empty stdin should be a quiet no-op or a refusal, not exit {proc.returncode}: {proc.stderr[:300]}")
    if proc.stdout.strip():
        json.loads(proc.stdout)  # whatever it prints, a host has to be able to parse it
