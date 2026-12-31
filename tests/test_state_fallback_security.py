"""Security matrix for the state-directory fallback.

Supervisor item 8 names the cases: symbolic links, ownership, linked worktrees, temporary-directory attacks, concurrent
sessions, secret redaction before artifact storage, and behaviour when the state store is unavailable. Each is a test
here rather than a sentence in a document.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from conftest import requires_posix_permissions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PY_EXE = sys.executable
def _unwritable_home() -> str:
    """A home that cannot be created on any platform, without relying on permission bits.

    "/nonexistent-readonly" is only unwritable where "/" is not writable by the user; a Windows runner can create a
    directory at the drive root, so the store opened there, the fallback never ran, and the test failed on its premise
    rather than on the behaviour. A path under a *file* cannot be created anywhere.
    """
    root = Path(tempfile.mkdtemp(prefix="hb-unwritable-"))
    blocker = root / "blocker"
    blocker.write_text("not a directory\n", encoding="utf-8")
    return str(blocker / "home")


UNWRITABLE = _unwritable_home()


def _env(home: str = UNWRITABLE, **extra) -> dict:
    env = {**os.environ, "HOME": home, "HOOKBRAKE_HOME": f"{home}/.hookbrake",
           "PYTHONPATH": str(ROOT / "src"), "PATH": os.environ.get("PATH", "")}
    env.update(extra)
    return env


def _cli(*args: str, cwd: Path, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", *args], cwd=str(cwd), env=env or _env(),
                          capture_output=True, text=True, timeout=90)


def _task(d: Path, lines: int = 600, secret: bool = False) -> None:
    body = "\\n".join(f"[build] compiling module_{i}.o" for i in range(lines))
    if secret:
        body += "\\nAWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE\\npassword=hunter2-supersecret-value"
    # A Python task, not a shell script: `bash task.sh` is WSL on Windows, which the runner does not have.
    (d / "task.py").write_text(f"print('''{body}''')\n", encoding="utf-8")


def _import_cfg():
    sys.path.insert(0, str(ROOT / "src"))
    from hookbrake import config

    return config


def test_a_symlinked_git_directory_is_not_followed(tmp_path):
    """A .git symlink can point anywhere; writing through it is the temporary-directory attack."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    (work / ".git").symlink_to(elsewhere, target_is_directory=True)
    _task(work)
    out = _cli("wrap", "--", PY_EXE, "task.py", cwd=work)
    assert out.returncode == 0, out.stderr
    assert not (elsewhere / "hookbrake").exists(), "state must not be written through a symlinked .git"
    cfg = _import_cfg()
    fallback = cfg.fallback_state_dir(work)
    assert fallback is None or elsewhere not in fallback.parents


def test_a_linked_worktree_uses_the_real_git_directory(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(main), "-c", "user.email=a@b.c", "-c", "user.name=t",
                    "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", str(wt)], check=True)
    cfg = _import_cfg()
    fallback = cfg.fallback_state_dir(wt)
    assert fallback is not None
    # the real git directory for a linked worktree is <main>/.git/worktrees/<name>
    assert str(fallback).startswith(str(main / ".git")), fallback
    assert fallback.name == "hookbrake"


def test_a_preexisting_fallback_path_that_is_a_symlink_is_refused(tmp_path):
    cfg = _import_cfg()
    work = tmp_path / "work"
    work.mkdir()
    base = cfg.fallback_state_dir(work)
    assert base is not None
    victim = tmp_path / "victim"
    victim.mkdir()
    if base.exists():
        base.rmdir()
    base.symlink_to(victim, target_is_directory=True)
    try:
        assert cfg.fallback_state_dir(work) is None, "a symlinked fallback path must not be written through"
    finally:
        base.unlink()


@pytest.mark.skipif(os.name != "posix" or not hasattr(os, "geteuid"), reason="posix ownership only")
def test_a_fallback_directory_owned_by_another_user_is_refused(tmp_path):
    cfg = _import_cfg()
    work = tmp_path / "work"
    work.mkdir()
    base = cfg.fallback_state_dir(work)
    assert base is not None
    base.mkdir(parents=True, exist_ok=True)
    original = base.stat().st_uid
    # Simulate a foreign owner: the check compares the directory's uid with the process euid, so patch the euid view.
    real_geteuid = os.geteuid
    try:
        os.geteuid = lambda: original + 1  # type: ignore[assignment]
        assert cfg.fallback_state_dir(work) is None
    finally:
        os.geteuid = real_geteuid  # type: ignore[assignment]


def test_concurrent_sessions_in_one_workspace_do_not_corrupt_the_store(tmp_path):
    (tmp_path / ".git").mkdir()
    _task(tmp_path, lines=50)
    procs = [subprocess.Popen([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", PY_EXE, "task.py"],
                              cwd=str(tmp_path), env=_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for _ in range(4)]
    outs = [p.communicate(timeout=90) for p in procs]
    assert all(p.returncode == 0 for p in procs), [o[1] for o in outs]
    db = tmp_path / ".git" / "hookbrake" / "state.db"
    assert db.exists()
    import sqlite3

    conn = sqlite3.connect(str(db))
    assert conn.execute("pragma integrity_check").fetchone()[0] == "ok"
    rows = conn.execute("select count(distinct session_id) from tool_calls").fetchone()[0]
    assert rows >= 1


def test_known_shape_secrets_are_redacted_before_the_artifact_is_stored(tmp_path):
    """The artifact is the recovery copy of what the model saw, and it must not hold a known-shape secret either.

    Finding recorded rather than fixed here: generic credential assignments (`password=...`, `secret: ...`) are only
    redacted under the strict policy. With the default policy they reach the model and the artifact verbatim. That is a
    policy choice with a false-positive cost, so it is pinned as current behaviour and reported, not silently flipped.
    """
    (tmp_path / ".git").mkdir()
    _task(tmp_path, lines=200, secret=True)
    out = _cli("wrap", "--", PY_EXE, "task.py", cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    art_dir = tmp_path / ".git" / "hookbrake" / "artifacts"
    blob = ""
    files = []
    if art_dir.is_dir():
        files = list(art_dir.glob("*.log"))
        for f in files:
            blob += f.read_text(errors="replace")
    for seen in (out.stdout, blob):
        assert "AKIAIOSFODNN7EXAMPLE" not in seen, "a known-shape key must not survive to the model or the store"
    for f in files:
        assert (f.stat().st_mode & 0o777) == 0o600


def test_generic_assignments_are_redacted_under_the_strict_policy():
    sys.path.insert(0, str(ROOT / "src"))
    from hookbrake.redactor import redact_secrets

    text = "password=hunter2-supersecret-value"
    assert "hunter2" in redact_secrets(text).text, "default policy leaves generic assignments alone"
    assert "hunter2" not in redact_secrets(text, strict=True).text


@requires_posix_permissions
def test_a_hostile_tmpdir_does_not_get_the_store_written_into_it(tmp_path):
    """TMPDIR is attacker-controllable in a shared environment. A read-only or foreign TMPDIR must not be written to."""
    _task(tmp_path, lines=50)
    hostile = tmp_path / "hostile"
    hostile.mkdir()
    hostile.chmod(0o500)
    env = _env(home=str(tmp_path / "blocked-home"))
    env["TMPDIR"] = str(hostile)
    env.pop("XDG_RUNTIME_DIR", None)
    out = subprocess.run([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", PY_EXE, "task.py"], cwd=str(tmp_path),
                         env=env, capture_output=True, text=True, timeout=90)
    hostile.chmod(0o700)
    assert out.returncode == 0, out.stderr
    assert "compiling module_0.o" in out.stdout
    assert sorted(p.name for p in hostile.iterdir()) == [], "nothing may be written into a directory we do not own"
    assert not (tmp_path / ".hookbrake").exists()


@requires_posix_permissions
def test_when_no_store_can_be_opened_the_command_runs_and_no_pointer_is_printed(tmp_path, monkeypatch, capfd):
    """The fail-open path, driven directly: both candidate locations refused."""
    import hookbrake.config as hbconfig
    from hookbrake import wrapper

    blocked = tmp_path / "blocked"
    blocked.mkdir()
    blocked.chmod(0o500)
    monkeypatch.setenv("HOME", str(blocked / "home"))
    monkeypatch.setenv("HOOKBRAKE_HOME", str(blocked / "home" / ".hookbrake"))
    monkeypatch.setattr(hbconfig, "fallback_state_dir", lambda cwd=None: None)
    try:
        rc = wrapper.run_wrapped_command([PY_EXE, "-c", "print('still-runs')"], cwd=str(blocked))
    finally:
        blocked.chmod(0o700)
    got = capfd.readouterr()
    assert rc == 0
    assert "still-runs" in got.out
    assert "hookbrake retrieve" not in got.out
    assert "no writable state store" in got.err and "not enforced in this session" in got.err
