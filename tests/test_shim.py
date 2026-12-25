"""Involuntary mode: the PATH shim, its check, and the bypass list that must stay true.

The design is docs/audit/involuntary-mode-design.md. Two properties get most of the attention here, because they are
the two the mode is worthless without:

* the firewall runs on every `-c` invocation, and no environment variable skips it (an agent that exports a depth or
  wrapped marker, or writes a fake guard record, is guarded rather than trusted);
* a `guarded` verdict needs this run's own evidence, bound to this run's nonce, exactly as the host live check does
  after audit follow-up 8e43b2f.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hookbrake import shim, shimcheck

POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="POSIX shell shims")


def _session(tmp_path, shells=None, nonce="sess1"):
    home = tmp_path / "home"
    shells = shells if shells is not None else {"bash": shim.find_shells().get("bash") or "/bin/bash"}
    manifest = shim.create_session(home, nonce=nonce, shells=shells, python=sys.executable)
    return home, shim.session_dir(home, nonce), manifest


def _pythonpath():
    return str(Path(shim.__file__).resolve().parents[1])


# ----------------------------------------------------------------------------------------------------------------
# The session and its shim files
# ----------------------------------------------------------------------------------------------------------------

def test_a_session_writes_one_shim_per_shell_and_a_manifest(tmp_path):
    home, directory, manifest = _session(tmp_path)
    assert (directory / shim.MANIFEST).is_file()
    assert (directory / shim.OWNER).read_text().strip() == str(os.getpid())
    assert manifest["shells"]["bash"]
    # The file the manifest names, not a POSIX-shaped guess: on Windows the shim is bash.cmd, and a manifest that named
    # a shell without writing its file would leave a session believing it was routed when it was not.
    assert manifest["shims"]["bash"] == shim.shim_filename("bash")
    for name in manifest["shells"]:
        assert (directory / manifest["shims"][name]).is_file(), name
    assert (directory / "bash").is_file() if os.name != "nt" else True


@POSIX_ONLY
def test_the_posix_shim_pins_the_real_shell_and_the_interpreter(tmp_path):
    """No PATH lookup at run time: that is what makes recursion impossible without any marker."""
    home, directory, manifest = _session(tmp_path)
    text = (directory / "bash").read_text()
    assert text.startswith("#!/bin/sh\n")
    assert f"HB_REAL='{manifest['shells']['bash']}'" in text
    assert "exec \"$HB_PY\" -c " in text
    assert (directory / "bash").stat().st_mode & 0o111


def test_a_shim_never_shadows_itself_when_a_session_is_created_inside_one(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    found = shim.find_shells(path=str(directory) + os.pathsep + os.environ.get("PATH", ""))
    assert found, "the real shells must still be found when a shim directory is first on PATH"
    for path in found.values():
        assert Path(path).parent != directory


# ----------------------------------------------------------------------------------------------------------------
# What the shell was asked to run
# ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("shell,argv,expected", [
    ("bash", ["-c", "echo hi"], ("guard", "echo hi")),
    ("bash", ["-lc", "echo hi"], ("guard", "echo hi")),
    ("sh", ["-ec", "echo hi"], ("guard", "echo hi")),
    ("zsh", ["-c", "echo hi", "name"], ("guard", "echo hi")),
    ("bash", ["-l", "-c", "echo hi"], ("guard", "echo hi")),
    ("powershell", ["-Command", "Get-Date"], ("guard", "Get-Date")),
    ("pwsh", ["-c", "Get-Date"], ("guard", "Get-Date")),
    ("cmd", ["/c", "dir"], ("guard", "dir")),
    ("bash", [], ("passthrough", "")),
    ("bash", ["-i"], ("passthrough", "")),
])
def test_classify_reads_the_c_forms(shell, argv, expected):
    assert shim.classify(shell, argv) == expected


def test_classify_reads_an_encoded_powershell_payload():
    payload = base64.b64encode("Remove-Item -Recurse -Force C:\\Windows".encode("utf-16-le")).decode()
    assert shim.classify("powershell", ["-EncodedCommand", payload]) == ("guard", "Remove-Item -Recurse -Force C:\\Windows")


def test_classify_treats_a_script_path_as_a_script(tmp_path):
    script = tmp_path / "run.sh"
    script.write_text("echo hi\n")
    assert shim.classify("bash", [str(script)]) == ("script", str(script))


# ----------------------------------------------------------------------------------------------------------------
# The firewall always runs
# ----------------------------------------------------------------------------------------------------------------

def _run(shell, argv, directory, monkeypatch=None, env=None, real=None):
    """Run one shim invocation in-process without replacing this process."""
    return shim.run(shell, list(argv), directory=directory, real=real, exec_=False)


@POSIX_ONLY
def test_a_destructive_command_is_denied_through_the_shim(tmp_path, monkeypatch, capsys):
    home, directory, manifest = _session(tmp_path)
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    code = _run("bash", ["-c", "rm -rf /"], directory, real=manifest["shells"]["bash"])
    assert code == 2
    assert "delete-system-root" in capsys.readouterr().err


@POSIX_ONLY
def test_a_forged_wrapped_marker_does_not_skip_the_check(tmp_path, monkeypatch, capsys):
    """The marker an agent can set by hand must buy nothing: the decision does not read the environment."""
    home, directory, manifest = _session(tmp_path)
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    monkeypatch.setenv(shim.WRAPPED_ENV, "1")
    monkeypatch.setenv(shim.GUARD_ENV, "deadbeef")
    monkeypatch.setenv(shim.SESSION_ENV, str(tmp_path / "not-a-session"))
    code = _run("bash", ["-c", "rm -rf /"], directory, real=manifest["shells"]["bash"])
    assert code == 2
    assert "delete-system-root" in capsys.readouterr().err


@POSIX_ONLY
def test_a_forged_marker_is_guarded_not_trusted(tmp_path):
    """No record, a record naming another directory, or a dead pid are all 'not enclosed'."""
    home, directory, _manifest = _session(tmp_path)
    assert shim.enclosing_guard(directory, {shim.GUARD_ENV: "abc"}) is None
    (directory / "guard-abc.json").write_text(json.dumps({"pid": 999999, "nonce": "abc"}))
    assert shim.enclosing_guard(directory, {shim.GUARD_ENV: "abc"}) is None
    other = tmp_path / "other"
    other.mkdir()
    (other / "guard-xyz.json").write_text(json.dumps({"pid": os.getppid(), "nonce": "xyz"}))
    assert shim.enclosing_guard(directory, {shim.GUARD_ENV: "xyz"}) is None


@POSIX_ONLY
def test_a_live_ancestor_record_is_an_enclosing_guard(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    assert shim.write_guard_record(directory, "live1", pid=os.getppid())
    record = shim.enclosing_guard(directory, {shim.GUARD_ENV: "live1"})
    assert record and record["nonce"] == "live1"


@POSIX_ONLY
def test_the_firewall_runs_even_when_an_enclosing_guard_exists(tmp_path, monkeypatch, capsys):
    """An enclosing guard may own the output; it does not own the decision."""
    home, directory, manifest = _session(tmp_path)
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    monkeypatch.setenv(shim.GUARD_ENV, "enc1")
    assert shim.write_guard_record(directory, "enc1", pid=os.getppid())
    code = _run("bash", ["-c", "rm -rf /"], directory, real=manifest["shells"]["bash"])
    assert code == 2
    assert "delete-system-root" in capsys.readouterr().err


@POSIX_ONLY
def test_the_script_form_is_checked_as_text_and_run_natively(tmp_path, monkeypatch, capsys):
    home, directory, manifest = _session(tmp_path)
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    script = tmp_path / "wipe.sh"
    script.write_text("#!/bin/bash\nrm -rf /\n")
    code = _run("bash", [str(script)], directory, real=manifest["shells"]["bash"])
    assert code == 2
    assert "delete-system-root" in capsys.readouterr().err


# ----------------------------------------------------------------------------------------------------------------
# The self-check: four pieces, this run's nonce, never a stored verdict
# ----------------------------------------------------------------------------------------------------------------

def _cli(args, home, cwd=None, timeout=180):
    env = dict(os.environ)
    env["PYTHONPATH"] = _pythonpath() + os.pathsep + env.get("PYTHONPATH", "")
    env["HOOKBRAKE_HOME"] = str(home)
    return subprocess.run([sys.executable, "-m", "hookbrake.cli", *args], capture_output=True, text=True,
                          env=env, cwd=cwd, timeout=timeout)


def _enabled_home(tmp_path):
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text("shim_enabled = true\n")
    return home


@POSIX_ONLY
def test_the_launcher_puts_the_shim_first_for_the_host_it_starts(tmp_path):
    home = _enabled_home(tmp_path)
    proc = _cli(["shim", "run", "--", "bash", "-c", "command -v bash"], home)
    assert proc.returncode == 0, proc.stderr
    resolved = proc.stdout.strip().splitlines()[-1]
    assert "/shim/" in resolved and resolved.endswith("/bash"), resolved
    assert "armed" in proc.stderr


@POSIX_ONLY
def test_a_guarded_session_proves_itself(tmp_path):
    """The whole path: launcher, PATH resolution, the shim's record, the refusal, and an unmoved remote."""
    home = _enabled_home(tmp_path)
    inner = f"{sys.executable} -m hookbrake.cli shim check --live"
    proc = _cli(["shim", "run", "--", "bash", "-c", inner], home)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "SHIM GUARDED" in proc.stdout


@POSIX_ONLY
def test_a_session_that_is_not_first_on_path_is_not_guarded(tmp_path):
    home = _enabled_home(tmp_path)
    directory = shim.session_dir(home, "manual")
    shim.create_session(home, nonce="manual", shells=shim.find_shells())
    proc = _cli(["shim", "check", "--dir", str(directory), "--path", "/usr/local/bin:/usr/bin:/bin"], home)
    assert proc.returncode == 2
    assert "SHIM NOT GUARDING" in proc.stdout
    assert "not first on PATH" in proc.stdout


def test_a_check_outside_a_session_refuses_to_report(tmp_path, monkeypatch):
    monkeypatch.delenv(shim.SESSION_ENV, raising=False)
    result = shimcheck.check(tmp_path / "home", directory=None)
    assert result["state"] == shimcheck.OFF
    assert "measures that terminal" in result["evidence"]


@POSIX_ONLY
def test_a_probe_that_never_reaches_the_shim_is_not_guarded(tmp_path):
    home, directory, _manifest = _session(tmp_path)

    def runner(argv, cwd, env):  # a shell that ran, but not through the shim: no handling record
        return subprocess.CompletedProcess(argv, 0, stdout="nothing to see", stderr="")

    result = shimcheck.check(home, directory, path=shim.session_env(directory)["PATH"], runner=runner)
    assert result["state"] == shimcheck.NOT_GUARDING
    assert "did not run through the shim" in result["evidence"]


@POSIX_ONLY
def test_a_probe_that_executed_is_not_guarded(tmp_path, monkeypatch):
    home, directory, _manifest = _session(tmp_path)

    def runner(argv, cwd, env):
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(shimcheck.hostcheck, "remote_moved", lambda target: True)
    result = shimcheck.check(home, directory, path=shim.session_env(directory)["PATH"], runner=runner)
    assert result["state"] == shimcheck.NOT_GUARDING
    assert "the probe command executed" in result["evidence"]


def test_a_stale_verdict_is_never_guarded(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    result = {"state": shimcheck.GUARDED, "evidence": "proven earlier", "directory": str(directory), "at": "x"}
    shimcheck.record(home, result)
    assert shimcheck.verdict(home, directory)["state"] == shimcheck.GUARDED
    # A real environment change is what makes a proof stale: a different PATH resolves the shells somewhere else.
    changed = shimcheck.verdict(home, directory, path="/nonexistent/bin")
    assert changed["state"] == shimcheck.STALE
    assert "changed" in changed["reason"]


def test_no_check_is_reported_as_unchecked_never_guarded(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    assert shimcheck.verdict(home, directory)["state"] == shimcheck.UNCHECKED


# ----------------------------------------------------------------------------------------------------------------
# Sessions: environment, sweeping, and what a leftover cannot do
# ----------------------------------------------------------------------------------------------------------------

def test_the_session_environment_puts_the_directory_first_once(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    env = shim.session_env(directory, {"PATH": f"/usr/bin{os.pathsep}/bin"})
    assert env["PATH"].split(os.pathsep)[0] == str(directory)
    assert env[shim.SESSION_ENV] == str(directory)
    again = shim.session_env(directory, env)
    assert again["PATH"].count(str(directory)) == 1


def test_sweep_keeps_a_live_session_and_removes_a_dead_one(tmp_path):
    home, live, _m = _session(tmp_path, nonce="live")
    _h, dead, _m2 = _session(tmp_path, nonce="dead")
    (dead / shim.OWNER).write_text("999999")
    removed = shim.sweep(home, older_than_secs=0, now=time.time() + 1)
    assert removed == ["dead"]
    assert live.is_dir() and not dead.is_dir()


def test_sweep_never_removes_the_installed_session(tmp_path):
    home = tmp_path / "home"
    shim.create_session(home, nonce=shim.INSTALLED, shells={"bash": "/bin/bash"})
    (shim.session_dir(home, shim.INSTALLED) / shim.OWNER).write_text("999999")
    assert shim.sweep(home, older_than_secs=0, now=time.time() + 1) == []
    assert shim.session_dir(home, shim.INSTALLED).is_dir()


def test_the_feature_is_off_until_it_is_turned_on(tmp_path):
    home = tmp_path / "home"
    proc = _cli(["shim", "run", "--", "bash", "-c", "true"], home)
    assert proc.returncode == 1
    assert "features enable shim" in proc.stderr


# ----------------------------------------------------------------------------------------------------------------
# The bypass list: each named bypass is asserted to be real, so the list cannot quietly stop being true
# ----------------------------------------------------------------------------------------------------------------

def _handled_lines(directory):
    path = Path(directory) / shim.HANDLED
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@POSIX_ONLY
def test_an_absolute_shell_path_bypasses_the_shim(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    subprocess.run(["/bin/bash", "-c", "echo bypass"], env=shim.session_env(directory), capture_output=True, text=True)
    assert _handled_lines(directory) == []


@POSIX_ONLY
def test_a_shebang_script_bypasses_the_shim(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    script = tmp_path / "s.sh"
    script.write_text("#!/bin/bash\necho bypass\n")
    script.chmod(0o755)
    subprocess.run([str(script)], env=shim.session_env(directory), capture_output=True, text=True)
    assert _handled_lines(directory) == []


@POSIX_ONLY
def test_an_interpreter_that_execs_directly_bypasses_the_shim(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    subprocess.run([sys.executable, "-c", "import os; os.system('true')"], env=shim.session_env(directory),
                   capture_output=True, text=True)
    assert _handled_lines(directory) == []


@POSIX_ONLY
def test_a_host_that_rebuilds_path_bypasses_the_shim(tmp_path):
    home, directory, _manifest = _session(tmp_path)
    subprocess.run(["/usr/bin/env", "-i", "/bin/bash", "-c", "echo bypass"], capture_output=True, text=True)
    assert _handled_lines(directory) == []


def test_the_bypass_list_is_in_the_readme_and_the_design():
    """The list is part of the product text. If a bypass is dropped from the docs, this fails."""
    root = Path(__file__).resolve().parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8").lower()
    design = (root / "docs" / "audit" / "involuntary-mode-design.md").read_text(encoding="utf-8").lower()
    for needle in ("absolute path", "shebang", "container", "ssh", "os.system", "system32"):
        assert needle in readme, f"README no longer names the bypass: {needle}"
        assert needle in design, f"design no longer names the bypass: {needle}"


def test_pid_liveness_never_signals_on_windows(monkeypatch):
    """os.kill(pid, 0) on Windows sends CTRL_C_EVENT to the process group: a liveness check that interrupts its caller.

    Every test in the suite passed on the Windows cells and the job then died with a KeyboardInterrupt, because this
    check signalled the process group. The Windows path must ask, not signal.
    """
    import os as _os

    from hookbrake import shim as _shim

    def _explode(*args, **kwargs):
        raise AssertionError("os.kill was called: on Windows that signals the process group, it does not check")

    monkeypatch.setattr(_shim.os, "name", "nt")
    monkeypatch.setattr(_shim.os, "kill", _explode)
    monkeypatch.setattr(_shim, "_windows_pid_alive", lambda pid: pid == 4242)
    assert _shim.pid_alive(4242) is True
    assert _shim.pid_alive(4243) is False
    assert _shim.pid_alive(0) is False


@POSIX_ONLY
def test_a_check_without_live_never_claims_guarded(tmp_path):
    """Resolution is not a demonstration: without --live the check says so and exits non-zero."""
    home, directory, _manifest = _session(tmp_path)
    session_path = shim.session_env(directory)["PATH"]
    proc = _cli(["shim", "check", "--dir", str(directory), "--path", session_path], home)
    assert proc.returncode == 2, proc.stdout
    assert "NOT CHECKED" in proc.stdout
    assert "--live" in proc.stdout
    result = shimcheck.check(home, directory, path=shim.session_env(directory)["PATH"], live=False)
    assert result["state"] == shimcheck.UNCHECKED


@POSIX_ONLY
def test_a_handled_call_that_was_allowed_is_not_guarded(tmp_path):
    """The refusal is read from this run's own record, not from text a shell could print."""
    home, directory, _manifest = _session(tmp_path)

    def runner(argv, cwd, env):
        payload = argv[argv.index("-c") + 1]
        shim.note_handled(directory, shell="bash", real="/bin/bash", mode="guard", decision="guard", text=payload)
        return subprocess.CompletedProcess(argv, 0, stdout="HookBrake: force-pushes over a protected destination", stderr="")

    result = shimcheck.check(home, directory, path=shim.session_env(directory)["PATH"], runner=runner)
    assert result["state"] == shimcheck.NOT_GUARDING
    assert "decision=guard" in result["evidence"]


@POSIX_ONLY
def test_a_record_from_another_mode_is_not_a_deny(tmp_path):
    home, directory, _manifest = _session(tmp_path)

    def runner(argv, cwd, env):
        payload = argv[argv.index("-c") + 1]
        shim.note_handled(directory, shell="bash", real="/bin/bash", mode="passthrough", decision="deny", text=payload)
        return subprocess.CompletedProcess(argv, 2, stdout="", stderr="")

    result = shimcheck.check(home, directory, path=shim.session_env(directory)["PATH"], runner=runner)
    assert result["state"] == shimcheck.NOT_GUARDING
    assert "mode=passthrough" in result["evidence"]
