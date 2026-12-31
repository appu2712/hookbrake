"""`hbw` must run the model's command even when its state home is not the hook's.

In the Codex runs a token that the hook had written came back "that command token has no saved command", and the same
token worked later: the hook and the shim were resolving different state homes, because the host can run one of them
inside a sandbox with its own HOME. A token is a hash of the command text, so any home holding `<token>.cmd` is
authoritative. These tests pin both halves: a token found in another home runs the command and says where it came from,
and a token found nowhere says exactly where it looked.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import autowrap, cli  # noqa: E402
from hookbrake.config import load_config  # noqa: E402


def _homes(tmp_path, monkeypatch):
    """A resolved HookBrake home and a different user home, which is the field situation."""
    (tmp_path / "ws" / ".git").mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(tmp_path / "ws")
    state = tmp_path / "state"
    home = tmp_path / "home"
    home.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOOKBRAKE_HOME", str(state))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    return state, home


def _save_command(directory: Path, text: str) -> str:
    import hashlib

    directory.mkdir(parents=True, exist_ok=True)
    token = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    (directory / f"{token}.cmd").write_text(text, encoding="utf-8")
    return token


def test_the_writer_and_the_reader_use_the_same_directory(tmp_path, monkeypatch):
    _homes(tmp_path, monkeypatch)
    cfg = load_config()
    from hookbrake.config import workspace_state_dir

    # Primary is the workspace, where a sandboxed reader can see it; the global home is the fallback.
    assert autowrap.cmds_dir_for(cfg) == workspace_state_dir(tmp_path / "ws") / "cmds"
    assert cfg.artifacts_dir.parent / "cmds" in autowrap.candidate_cmds_dirs(cfg)


@pytest.mark.skipif(os.name == "nt", reason="the wrapped command is run through bash")
def test_a_token_in_another_home_runs_the_command_and_says_so(tmp_path, monkeypatch, capsys):
    state, home = _homes(tmp_path, monkeypatch)
    marker = tmp_path / "ran.txt"
    token = _save_command(home / ".hookbrake" / "cmds", f"echo ran > {marker}")
    assert not (state / "cmds" / f"{token}.cmd").exists()      # the resolved home really does not have it

    code = cli.hbw_main([token])
    err = capsys.readouterr().err
    assert code == 0, err
    assert marker.read_text(encoding="utf-8").strip() == "ran"
    assert "not in the state home resolved here" in err, err
    assert str(home / ".hookbrake" / "cmds") in err
    assert str(tmp_path / "ws" / ".hookbrake" / "cmds") in err      # the primary location, named in the note


def test_a_token_found_nowhere_says_where_it_looked(tmp_path, monkeypatch, capsys):
    state, home = _homes(tmp_path, monkeypatch)
    code = cli.hbw_main(["0123456789ab"])
    err = capsys.readouterr().err
    assert code == 2
    assert "no saved command" in err
    assert "state home resolved here:" in err and str(tmp_path / "ws" / ".hookbrake" / "cmds") in err, err
    assert "searched:" in err and str(home / ".hookbrake" / "cmds") in err, err


def test_the_search_covers_every_home_the_hook_could_have_used(tmp_path, monkeypatch):
    state, home = _homes(tmp_path, monkeypatch)
    cfg = load_config()
    dirs = [str(d) for d in autowrap.candidate_cmds_dirs(cfg)]
    assert dirs[0] == str(tmp_path / "ws" / ".hookbrake" / "cmds")   # the workspace comes first
    assert str(state / "cmds") in dirs                               # the global home is still searched
    assert str(home / ".hookbrake" / "cmds") in dirs
    assert str(home / ".local" / "state" / "hookbrake" / "cmds") in dirs
