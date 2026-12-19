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


def test_state_goes_into_the_git_directory_and_not_the_working_tree(tmp_path):
    _repo(tmp_path)
    _big_task(tmp_path)
    out = _cli("wrap", "--", PY_EXE, "task.py", cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert (tmp_path / ".git" / "hookbrake" / "state.db").exists()
    assert not (tmp_path / ".hookbrake").exists(), "the working tree must stay clean"
    assert sorted(p.name for p in tmp_path.iterdir()) == [".git", "task.py"]


@requires_posix_permissions
def test_state_and_artifacts_are_owner_only(tmp_path):
    _repo(tmp_path)
    _big_task(tmp_path)
    _cli("wrap", "--", PY_EXE, "task.py", cwd=tmp_path)
    base = tmp_path / ".git" / "hookbrake"
    assert _mode(base) == 0o700
    assert _mode(base / "state.db") == 0o600


@requires_posix_permissions
def test_a_workspace_that_is_not_a_repository_gets_a_private_temp_store(tmp_path):
    _big_task(tmp_path)
    out = _cli("wrap", "--", PY_EXE, "task.py", cwd=tmp_path)
    assert out.returncode == 0, out.stderr
    assert not (tmp_path / ".hookbrake").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["task.py"]
    sys.path.insert(0, str(ROOT / "src"))
    from hookbrake.config import fallback_state_dir

    alt = fallback_state_dir(tmp_path)
    assert alt.exists()
    assert tmp_path not in alt.parents, "the fallback must live outside the workspace"
    assert _mode(alt) == 0o700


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
