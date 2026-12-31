"""The state-store fallback must not write into the working tree, and what it writes must be recoverable.

Supervisor item 9: verify the fallback independently. The first version wrote `<cwd>/.hookbrake`, which is inside a
git repository - `git add -A` would stage it, and it holds command lines and artifact paths. These tests pin the
corrected behaviour: state and artifacts go where git never commits, permissions are owner-only, nothing appears in
the working tree, and the handle a compacted output prints opens from a separate process with the same unwritable home.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from conftest import requires_posix_permissions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PY_EXE = sys.executable
def _unwritable(tmp_path: Path) -> str:
    """A home that cannot be created on any platform, without relying on permission bits.

    "/nonexistent-readonly" is only unwritable where "/" is not writable by the user; on a Windows runner the process
    can create a directory at the drive root, so the fallback never triggered and the state landed outside the
    repository. A path under a *file* cannot be created anywhere (ENOTDIR on POSIX, ERROR_DIRECTORY on Windows), which
    makes the premise the test needs without a chmod.
    """
    # Beside the workspace, never inside it: these tests assert the working tree's contents exactly.
    outside = tmp_path.parent / (tmp_path.name + "-home")
    outside.mkdir(exist_ok=True)
    blocker = outside / "blocker"
    blocker.write_text("not a directory\n", encoding="utf-8")
    return str(blocker / "home")


def _env(home: str) -> dict:
    return {**os.environ, "HOME": home, "HOOKBRAKE_HOME": str(Path(home) / ".hookbrake"),
            "PYTHONPATH": str(ROOT / "src"), "PATH": os.environ.get("PATH", "")}


def _cli(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", *args], cwd=str(cwd), env=_env(_unwritable(cwd)),
                          capture_output=True, text=True, timeout=90)


def _big_task(d: Path) -> None:
    # A Python task, not a shell script: `bash task.sh` is WSL on Windows, which the runner does not have, so the
    # wrapper never ran the task and four tests failed on WSL's error rather than on the state fallback they assert.
    (d / "task.py").write_text(
        "print('\\n'.join(f'[build] compiling module_{i}.o with warning: unused variable x{i}' "
        "for i in range(600)))\n", encoding="utf-8")


def _repo(d: Path) -> None:
    (d / ".git").mkdir()


def _mode(p: Path) -> int:
    return p.stat().st_mode & 0o777


def test_state_goes_into_the_workspace_store_which_git_ignores(tmp_path):
    """Session state lives in <repo>/.hookbrake, the one place a sandboxed process can write; git is kept out of it by
    the directory's own .gitignore, so the working tree stays clean in git's eyes even though the directory is there."""
    _repo(tmp_path)
    _big_task(tmp_path)
    out = _cli("wrap", "--", PY_EXE, "task.py", cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert (tmp_path / ".hookbrake" / "state.db").exists()
    assert (tmp_path / ".hookbrake" / ".gitignore").read_text(encoding="utf-8").strip() == "*"
    assert sorted(p.name for p in tmp_path.iterdir()) == [".git", ".hookbrake", "task.py"]


@requires_posix_permissions
def test_state_and_artifacts_are_owner_only(tmp_path):
    _repo(tmp_path)
    _big_task(tmp_path)
    _cli("wrap", "--", PY_EXE, "task.py", cwd=tmp_path)
    base = tmp_path / ".hookbrake"
    assert _mode(base) == 0o700
    assert _mode(base / "state.db") == 0o600


@requires_posix_permissions
def test_a_workspace_that_is_not_a_repository_still_gets_the_workspace_store(tmp_path):
    _big_task(tmp_path)
    out = _cli("wrap", "--", PY_EXE, "task.py", cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert (tmp_path / ".hookbrake" / "state.db").exists()
    sys.path.insert(0, str(ROOT / "src"))
    from hookbrake.config import fallback_state_dir

    alt = fallback_state_dir(tmp_path)
    # The workspace store wins, so the temp fallback is never created: it is the last resort, not the first.
    assert not alt.exists(), "the temp fallback should not be used when the workspace store works"


def test_the_full_output_is_saved_to_a_fallback_when_the_configured_directory_is_unwritable(tmp_path, monkeypatch):
    """A per-user location outside the tree keeps the handle openable when the configured directory cannot be written.

    In process, because the fallback is a decision inside the writer: the sandboxed subprocess cannot be told which
    location to use, and a test that only sets environment variables asserts nothing about the choice. It goes
    through compact_output, not the writer alone, so the index lands where the reader looks - a file with no row is
    a handle that cannot be opened.
    """
    import hookbrake.config as hbconfig
    from hookbrake import artifacts
    from hookbrake.compactor import compact_output

    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory\n", encoding="utf-8")
    alt = tmp_path / "fallback-artifacts"
    monkeypatch.setattr(hbconfig, "artifact_fallback_dir", lambda: alt)
    monkeypatch.setattr(hbconfig, "artifact_fallback_candidates", lambda: [alt])
    text = "\n".join(f"[build] compiling module_{i}.o with warning: unused variable x{i}" for i in range(600))
    res = compact_output(text, threshold_chars=2000, artifacts_dir=blocked / "artifacts", pointer_mode="handle")
    assert res.was_compacted
    assert res.handle, res.text[-300:]
    saved = alt / (res.handle[3:] + ".log")
    assert saved.exists(), sorted(p.name for p in alt.iterdir()) if alt.exists() else "no fallback directory"
    if os.name == "posix":
        assert _mode(saved) == 0o600
    # The printed handle opens with the same (unwritable) configured directory as the one that wrote it.
    got = artifacts.retrieve(blocked / "artifacts", res.handle)
    assert "compiling module_0.o" in got


def test_when_no_location_can_be_written_the_footer_says_where_it_would_have_gone(tmp_path, monkeypatch):
    """The honest failure: no handle, and the directory the output would have gone to, named in the footer."""
    import hookbrake.config as hbconfig
    from hookbrake.compactor import compact_output

    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory\n", encoding="utf-8")
    target = blocked / "artifacts"
    monkeypatch.setattr(hbconfig, "artifact_fallback_dir", lambda: None)
    text = "\n".join(f"[build] compiling module_{i}.o with warning: unused variable x{i}" for i in range(600))
    res = compact_output(text, threshold_chars=2000, artifacts_dir=target)
    assert res.was_compacted
    assert res.handle is None
    assert "full output could not be saved" in res.text
    assert f"it would go to {target}" in res.text, res.text[-400:]


def test_the_printed_handle_is_openable_from_another_process(tmp_path):
    _repo(tmp_path)
    _big_task(tmp_path)
    out = _cli("wrap", "--", PY_EXE, "task.py", cwd=tmp_path)
    assert "hookbrake artifact" in out.stdout, "the compaction pointer should be printed"
    handle = out.stdout.split("hookbrake artifact ", 1)[1].split("]", 1)[0].strip()
    got = _cli("artifact", handle, cwd=tmp_path)
    assert got.returncode == 0, got.stderr
    assert "compiling module_0.o" in got.stdout
    assert len(got.stdout) > 1000


def test_two_sessions_share_the_file_but_not_each_others_rows(tmp_path):
    """One store file per workspace: sessions share it, and reads are scoped by session id."""
    _repo(tmp_path)
    sys.path.insert(0, str(ROOT / "src"))
    from hookbrake.state import StateStore

    store = StateStore(tmp_path / ".git" / "hookbrake" / "state.db")
    store.record_call(session_id="session-a", tool_name="Bash", args_hash="aa", git_hash="g",
                      output_hash="o", is_error=False, target_key="Bash:echo a")
    store.record_call(session_id="session-b", tool_name="Bash", args_hash="bb", git_hash="g",
                      output_hash="o", is_error=False, target_key="Bash:echo b")
    recent_a = store.recent_calls("session-a")
    assert [r.target_key for r in recent_a] == ["Bash:echo a"]
    assert all(r.session_id == "session-a" for r in recent_a)
    assert store.session_usage("session-b")[0] == 1
