"""Audit finding C11: the style note could be delivered twice in one session.

The pre-tool hook delivered it once per session through a state marker; `hookbrake style-note` printed it with no
marker at all. A session that ran both got the note twice, which is duplicated model-visible context on a feature
whose entire purpose is to save context.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import cli, session_identity, state, stylenote  # noqa: E402
from hookbrake.adapters import HarnessType, HookEvent  # noqa: E402
from hookbrake.config import HookBrakeConfig  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch, capsys):
    cfg = HookBrakeConfig()
    cfg.home_dir = tmp_path / "hb"
    cfg.home_dir.mkdir(parents=True, exist_ok=True)
    cfg.concise_output_note = True
    monkeypatch.setattr(cli, "load_config", lambda *a, **k: cfg)
    store = state.StateStore(cfg.db_path)

    def scope_of(host_id: str, cwd: str) -> str:
        """The canonical marker key: the derived scope id, which both paths now use."""
        return session_identity.derive(host_id, cwd, integration="claude").scope_id

    def run_cli(payload: dict) -> str:
        monkeypatch.setattr(sys, "stdin", __import__("io").StringIO(json.dumps(payload)))
        capsys.readouterr()
        cli.main(["style-note"])
        return capsys.readouterr().out

    return cfg, store, run_cli


def test_C11_the_cli_path_marks_the_note_as_sent(env):
    cfg, store, run_cli = env
    out = run_cli({"session_id": "s1", "cwd": os.getcwd()})
    assert stylenote.NOTE in out
    assert store.has_metric(session_identity.derive("s1", os.getcwd(), integration="claude").scope_id,
                            stylenote.EVENT)


def test_C11_a_second_cli_delivery_in_the_same_session_is_suppressed(env):
    cfg, store, run_cli = env
    assert stylenote.NOTE in run_cli({"session_id": "s1"})
    assert run_cli({"session_id": "s1"}) == ""


def test_C11_the_hook_path_and_the_cli_path_share_the_marker(env):
    cfg, store, run_cli = env
    scope = session_identity.derive("s2", os.getcwd(), integration="claude").scope_id
    event = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id=scope, tool_name="Bash")
    assert stylenote.style_note_for(event, store, cfg) == stylenote.NOTE
    assert run_cli({"session_id": "s2", "cwd": os.getcwd()}) == "", "the note was delivered twice in one session"

    # and the other order
    assert stylenote.NOTE in run_cli({"session_id": "s3", "cwd": os.getcwd()})
    scope3 = session_identity.derive("s3", os.getcwd(), integration="claude").scope_id
    event3 = HookEvent(harness=HarnessType.CLAUDE, phase="pre_tool", session_id=scope3, tool_name="Bash")
    assert stylenote.style_note_for(event3, store, cfg) == ""


def test_C11_a_different_session_still_gets_the_note(env):
    cfg, store, run_cli = env
    assert stylenote.NOTE in run_cli({"session_id": "a"})
    assert stylenote.NOTE in run_cli({"session_id": "b"})
