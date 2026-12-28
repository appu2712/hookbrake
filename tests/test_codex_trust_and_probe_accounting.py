"""Two ways an install could say "guarded" about a guard that never ran, and what now stops it.

1. Codex loads `.codex/hooks.json` only for a project it trusts, and `--dangerously-bypass-hook-trust` does not change
   that. An install that prints "installed" and nothing else is describing a file the host may never read, so it now
   reads Codex's own `$CODEX_HOME/config.toml` and says which of the two applies.

2. The install proves the deny path by running the hook itself. That deny used to be written into `state.db` as a
   `firewall_blocked` session event under a synthetic session, so `hookbrake stats` on a project where nobody had run
   a command reported a block, and a liveness record no host wrote made the hook look loaded. A probe run now records
   `probe_blocked`, writes no liveness record, and is excluded from the totals.
"""
from __future__ import annotations

import io
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from hookbrake import cli, hostcheck
from hookbrake.state import StateStore


def _project(tmp_path: Path) -> Path:
    work = tmp_path / "work"
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    return work


def _codex_home(tmp_path: Path, body: str | None = None) -> Path:
    home = tmp_path / "codexhome"
    home.mkdir(parents=True, exist_ok=True)
    if body is not None:
        (home / "config.toml").write_text(body, encoding="utf-8")
    return home


def _rows(home: Path) -> list:
    with sqlite3.connect(home / "state.db") as conn:
        return list(conn.execute("SELECT session_id, event_type, reason FROM metrics"))


ROOT = Path(__file__).resolve().parents[1]


def _install(tmp_path: Path, monkeypatch, work: Path, codex_home: Path) -> str:
    hb = tmp_path / "hb"
    monkeypatch.setenv("HOOKBRAKE_HOME", str(hb))
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    # The proof runs the hook in a child process with the work directory as its cwd, so a relative PYTHONPATH would
    # not reach the package and the proof would fail for a reason that has nothing to do with what is being tested.
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "src"))
    monkeypatch.chdir(work)
    assert cli.main(["install", "--codex"]) == 0
    proof = json.loads((hb / "hostcheck.json").read_text(encoding="utf-8"))["hosts"]["codex"]["offline"]
    assert proof["proven"] is True, f"the install probe did not deny, so these tests would pass vacuously: {proof}"
    return str(hb)


# --- 1. project trust ---------------------------------------------------------------------------------------------

def test_a_trusted_project_is_reported_as_trusted(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    codex_home = _codex_home(tmp_path, f'[projects."{work}"]\ntrust_level = "trusted"\n')
    _install(tmp_path, monkeypatch, work, codex_home)

    out = capsys.readouterr().out
    assert "codex trust    project trusted" in out, out
    assert "NOT trusted" not in out, out
    # Trust in the config is only half of it: Codex also requires the hook itself to be reviewed, and a line that
    # says "trusted" and stops would present one requirement as sufficient.
    assert "the hook reviewed too" in out, out
    assert "The project flag alone does not run the hook." in out, out


def test_an_untrusted_project_says_so_and_gives_the_command(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    codex_home = _codex_home(tmp_path)  # no config.toml at all: no project is trusted
    _install(tmp_path, monkeypatch, work, codex_home)

    out = capsys.readouterr().out
    assert "NOT trusted" in out, out
    assert "codex exec --trust" in out, "the user must be given the route, not only the problem"
    assert f'[projects."{work}"] trust_level = "trusted"' in out, out
    assert "--dangerously-bypass-hook-trust" in out, out
    assert "Neither one is enough on its own" in out, (
        "each flag is necessary and neither is sufficient; a message that names one misleads")


def test_an_explicitly_untrusted_project_names_the_recorded_value(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    codex_home = _codex_home(tmp_path, f'[projects."{work}"]\ntrust_level = "untrusted"\n')
    _install(tmp_path, monkeypatch, work, codex_home)

    out = capsys.readouterr().out
    assert "NOT trusted" in out, out
    assert "'untrusted'" in out, out


def test_trust_recorded_at_the_repository_root_covers_a_subdirectory(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    sub = work / "src"
    sub.mkdir()
    codex_home = _codex_home(tmp_path, f'[projects."{work}"]\ntrust_level = "trusted"\n')
    _install(tmp_path, monkeypatch, sub, codex_home)

    out = capsys.readouterr().out
    assert "codex trust    project trusted" in out, out


def test_codex_home_defaults_and_reads_the_environment(tmp_path, monkeypatch):
    codex_home = _codex_home(tmp_path, '[projects."/somewhere"]\ntrust_level = "trusted"\n')
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    assert hostcheck.codex_home() == codex_home
    record = hostcheck.codex_project_trust(Path("/somewhere"))
    assert record["trusted"] is True
    assert record["config"] == str(codex_home / "config.toml")


def test_an_unreadable_config_is_unknown_not_trusted(tmp_path):
    codex_home = _codex_home(tmp_path)
    (codex_home / "config.toml").write_bytes(b"\xff\xfe not text")
    record = hostcheck.codex_project_trust(tmp_path, codex_home_dir=codex_home)
    assert record["trusted"] is False


# --- 2. the probe is not a session -------------------------------------------------------------------------------

def test_the_install_probe_records_a_probe_and_no_session_event(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    codex_home = _codex_home(tmp_path)
    home = Path(_install(tmp_path, monkeypatch, work, codex_home))
    capsys.readouterr()

    rows = _rows(home)
    assert ("probe_blocked", "force-push-primary") in [(r[1], r[2]) for r in rows], rows
    assert not [r for r in rows if r[1] == "firewall_blocked"], f"a probe deny became a session block: {rows}"


def test_stats_do_not_count_the_probe(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    codex_home = _codex_home(tmp_path)
    home = Path(_install(tmp_path, monkeypatch, work, codex_home))
    capsys.readouterr()

    stats = StateStore(home / "state.db").get_lifetime_stats()
    assert stats["firewall_blocks"] == 0, stats
    assert stats["total_events_triggered"] == 0, stats


def test_the_probe_does_not_claim_the_host_loaded_the_hook(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    codex_home = _codex_home(tmp_path)
    home = Path(_install(tmp_path, monkeypatch, work, codex_home))
    capsys.readouterr()

    recorded = json.loads((home / "hostcheck.json").read_text(encoding="utf-8"))
    assert "offline" in recorded["hosts"]["codex"], recorded
    assert "hook_seen_at" not in recorded["hosts"]["codex"], (
        "a liveness record written by our own proof reads as a host loading the hook")


def test_a_real_host_deny_still_records_a_session_event(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    codex_home = _codex_home(tmp_path)
    home = Path(_install(tmp_path, monkeypatch, work, codex_home))
    capsys.readouterr()

    payload = {"hook_event_name": "PreToolUse", "session_id": "session-1", "tool_name": "Bash",
               "tool_input": {"command": "git push --force origin main"}, "cwd": str(work)}
    monkeypatch.delenv(hostcheck.PROBE_ENV, raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    assert cli.main(["hook", "--harness", "codex"]) == 0

    rows = _rows(home)
    blocked = [r for r in rows if r[1] == "firewall_blocked"]
    assert blocked, f"a host deny must still be a session event: {rows}"
    assert blocked[-1][2] == "force-push-primary"
    assert blocked[-1][0] != "", "the deny belongs to the session that made it"


def test_is_probe_run_reads_the_environment():
    assert hostcheck.is_probe_run({}) is None
    assert hostcheck.is_probe_run({hostcheck.PROBE_ENV: "offline"}) == "offline"
    assert hostcheck.is_probe_run({hostcheck.PROBE_ENV: "  "}) is None


@pytest.mark.parametrize("body", ['[projects."{p}"]\ntrust_level = "trusted"\n',
                                  '[projects."{p}"]\ntrust_level="trusted"\n'])
def test_the_config_reader_accepts_both_spellings_of_the_key(tmp_path, body):
    work = _project(tmp_path)
    codex_home = _codex_home(tmp_path, body.format(p=work))
    assert hostcheck.codex_project_trust(work, codex_home_dir=codex_home)["trusted"] is True


def test_install_from_a_subdirectory_proves_the_file_it_wrote(tmp_path, monkeypatch, capsys):
    """The hook file is written at the repository root; the proof must read that file, not the current directory."""
    work = _project(tmp_path)
    sub = work / "src"
    sub.mkdir()
    codex_home = _codex_home(tmp_path, f'[projects."{work}"]\ntrust_level = "trusted"\n')
    _install(tmp_path, monkeypatch, sub, codex_home)  # _install asserts the proof denied

    assert (work / ".codex" / "hooks.json").exists(), "the install writes at the repository root"
    out = capsys.readouterr().out
    assert "codex trust    project trusted" in out, out


def test_the_advice_names_the_repository_root_not_the_subdirectory(tmp_path, monkeypatch, capsys):
    work = _project(tmp_path)
    sub = work / "src"
    sub.mkdir()
    codex_home = _codex_home(tmp_path)
    _install(tmp_path, monkeypatch, sub, codex_home)

    out = capsys.readouterr().out
    assert f'[projects."{work}"] trust_level = "trusted"' in out, out
