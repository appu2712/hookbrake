"""The wrapper must run the command even when it cannot open its state store.

Found in W2 path B: the agent invoked `hookbrake wrap -- bash task.sh` inside the host sandbox, where the home directory
is read-only, and the wrapper printed "cannot open state store" and ran nothing. That breaks the only no-installation
route, and it fails in the worst way - a command that silently never ran.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import requires_posix_permissions  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PY_EXE = sys.executable


def _wrap(cwd: Path, env: dict, *cmd: str) -> subprocess.CompletedProcess:
    return subprocess.run([PY_EXE, "-m", "hookbrake.cli", "wrap", "--", *cmd], cwd=str(cwd), env=env,
                          capture_output=True, text=True, timeout=120)


def _env(home: str, tmp_path: Path) -> dict:
    return {**os.environ, "HOME": home, "HOOKBRAKE_HOME": str(Path(home) / ".hookbrake"),
            "PYTHONPATH": str(ROOT / "src"), "PATH": os.environ.get("PATH", "")}

def _unwritable(tmp_path: Path) -> str:
    """A home that cannot be created on any platform, without relying on permission bits.

    "/nonexistent-readonly" is only unwritable where "/" is not writable by the user; on a Windows runner the process
    can create a directory at the drive root, so the fallback never triggered. A path under a *file* cannot be created
    anywhere, which is the premise these tests need.
    """
    outside = tmp_path.parent / (tmp_path.name + "-home")
    outside.mkdir(exist_ok=True)
    blocker = outside / "blocker"
    blocker.write_text("not a directory\n", encoding="utf-8")
    return str(blocker / "home")


@requires_posix_permissions
def test_the_command_runs_when_the_home_directory_is_unwritable(tmp_path):
    out = _wrap(tmp_path, _env(_unwritable(tmp_path), tmp_path), PY_EXE, "-c", "print('hello-from-task')")
    assert "hello-from-task" in out.stdout, out.stderr
    assert out.returncode == 0


def test_it_falls_back_to_the_workspace_store(tmp_path):
    """A read-only home falls back to the workspace store, which is where a sandboxed process can write.

    It is session state only - the store is gitignored and self-ignoring - and it is not where decisions live: those
    stay in the global store the hook opens.
    """
    _wrap(tmp_path, _env(_unwritable(tmp_path), tmp_path), PY_EXE, "-c", "print('x')")
    assert (tmp_path / ".hookbrake" / "state.db").exists(), "the workspace store should be created"
    assert (tmp_path / ".hookbrake" / ".gitignore").read_text(encoding="utf-8").strip() == "*"


def test_the_commands_own_exit_code_is_preserved(tmp_path):
    out = _wrap(tmp_path, _env(_unwritable(tmp_path), tmp_path), PY_EXE, "-c", "import sys;sys.exit(3)")
    assert out.returncode == 3


def test_when_no_store_can_be_opened_at_all_it_runs_unwrapped_and_says_so(tmp_path, monkeypatch, capfd):
    """Both storage paths fail: the command still runs with stateless redaction."""
    import hookbrake.config as hbconfig
    from hookbrake import wrapper

    # Neither path can be created on any platform: both sit under a *file*. chmod(0o500) was the earlier premise and it
    # holds only on POSIX - a Windows process can still create a directory inside a read-only one, so the store opened,
    # nothing fell back, and the test failed on its premise instead of on the behaviour it is named for.
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory\n", encoding="utf-8")
    monkeypatch.setenv("HOME", str(blocked / "home"))
    monkeypatch.setenv("HOOKBRAKE_HOME", str(blocked / "home" / ".hookbrake"))
    monkeypatch.setattr(hbconfig, "fallback_state_dir", lambda cwd=None: blocked / "alt")
    # The workspace store is the first fallback now, so the "nothing at all" case has to block it too.
    monkeypatch.setattr(hbconfig, "workspace_state_dir", lambda cwd=None, create=False: None)
    rc = wrapper.run_wrapped_command([PY_EXE, "-c", "print('still-runs')"], cwd=str(tmp_path))
    err = capfd.readouterr()
    assert rc == 0
    assert "still-runs" in err.out
    assert "no writable state store" in err.err and "not enforced in this session" in err.err


def test_unavailable_store_does_not_skip_stateless_firewall(monkeypatch, tmp_path, capsys):
    from hookbrake import wrapper
    from hookbrake.firewall import FirewallResult
    monkeypatch.setattr(wrapper, '_open_state_store', lambda *_: None)
    monkeypatch.setattr(wrapper, 'check_pre_tool_firewall',
                        lambda *_: FirewallResult(False, 'deny', 'synthetic refusal', 'test-policy'))
    def unexpected(*_):
        raise AssertionError('a refused command was dispatched')
    monkeypatch.setattr(wrapper, '_run_without_store', unexpected)
    assert wrapper.run_wrapped_command(['echo','ordinary test input'],cwd=str(tmp_path))==2
    assert 'synthetic refusal' in capsys.readouterr().err


def test_no_store_still_scrubs_both_streams_and_keeps_exit_code(monkeypatch, tmp_path, capfd):
    from hookbrake import wrapper
    monkeypatch.setattr(wrapper,'_open_state_store',lambda *_:None)
    program=tmp_path/'task.py'
    program.write_text('import sys\nprint("before password=hcOnlySyntheticPass9001")\n'
                       'print("after api_key=localFixtureKey9002",file=sys.stderr)\nraise SystemExit(7)\n')
    rc=wrapper.run_wrapped_command([sys.executable,str(program)],cwd=str(tmp_path))
    out,err=capfd.readouterr()
    assert rc==7 and 'before password=<REDACTED:' in out and 'after api_key=<REDACTED:' in err
    assert 'hcOnlySyntheticPass9001' not in out+err and 'localFixtureKey9002' not in out+err
    assert 'retrieve' not in out+err and list(tmp_path.iterdir())==[program]


def test_no_store_withholds_oversize_or_non_utf8_not_partial_prefix(monkeypatch,tmp_path,capfd):
    from hookbrake import wrapper
    monkeypatch.setattr(wrapper,'_open_state_store',lambda *_:None)
    monkeypatch.setattr(wrapper,'_STATELESS_STREAM_LIMIT',16)
    code='import os; os.write(1,b"x"*40); os.write(2,bytes((255,))); raise SystemExit(9)'
    assert wrapper.run_wrapped_command([sys.executable,'-c',code],cwd=str(tmp_path))==9
    out,err=capfd.readouterr()
    assert not out and 'stdout withheld' in err and 'stderr withheld' in err


def test_no_store_opt_out_and_clean_bytes(monkeypatch,tmp_path,capfdbinary):
    from hookbrake import wrapper
    monkeypatch.setattr(wrapper,'_open_state_store',lambda *_:None)
    code='import os; os.write(1,b"one\\r\\ntwo\\n")'
    assert wrapper.run_wrapped_command([sys.executable,'-c',code],cwd=str(tmp_path))==0
    assert capfdbinary.readouterr().out==b'one\r\ntwo\n'
    assert wrapper.run_wrapped_command([sys.executable,'-c',code],cwd=str(tmp_path),redact=False)==0
    assert capfdbinary.readouterr().out==b'one\r\ntwo\n'
