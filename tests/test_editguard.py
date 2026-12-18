import json, os, subprocess, sys
from pathlib import Path
import pytest
from hookbrake.editguard import edit_guard_notice, is_test_path, patch_paths, MAX_NOTICES

P_HELPER = "*** Begin Patch\n*** Update File: src/flask_login/test_client.py\n@@\n+x\n*** End Patch"
P_SRC = "*** Begin Patch\n*** Update File: src/flask_login/utils.py\n@@\n+x\n*** End Patch"

def test_paths():
    assert patch_paths(P_HELPER) == ["src/flask_login/test_client.py"]
    assert patch_paths(None) == [] and patch_paths(5) == []

@pytest.mark.parametrize("p,exp", [("src/flask_login/test_client.py", True), ("tests/test_x.py", True), ("conftest.py", True),
    ("src\\pkg\\tests\\helper.py", True), ("src/flask_login/utils.py", False), ("src/flask_login/login_manager.py", False), ("docs/contest.py", False)])
def test_is_test_path(p, exp):
    assert is_test_path(p) is exp

def test_silent_on_source_patch(tmp_path):
    assert edit_guard_notice(P_SRC, tmp_path, "s") == ""
    assert not list(tmp_path.glob("*.count"))

def test_notice_then_cap(tmp_path):
    # v3c F2b: the same test path fires once per session, then stays silent.
    first = edit_guard_notice(P_HELPER, tmp_path, "s")
    assert first and "test_client.py" in first
    assert edit_guard_notice(P_HELPER, tmp_path, "s") == ""
    assert edit_guard_notice(P_HELPER, tmp_path, "other")  # separate session counts separately


def test_notice_cap_counts_distinct_paths(tmp_path):
    # v3c F2b: MAX_NOTICES caps how many distinct test paths ever get a notice.
    for i in range(MAX_NOTICES + 2):
        out = edit_guard_notice(P_HELPER.replace("test_client.py", f"test_{i}.py"), tmp_path, "s")
        assert bool(out) == (i < MAX_NOTICES)
    # an already-notified path still stays silent
    assert edit_guard_notice(P_HELPER.replace("test_client.py", "test_0.py"), tmp_path, "s") == ""

def run_hook(patch, mode, tmp_path):
    env = dict(os.environ, HOOKBRAKE_CODEX_MODE=mode, HOME=str(tmp_path), USERPROFILE=str(tmp_path), XDG_DATA_HOME=str(tmp_path), XDG_STATE_HOME=str(tmp_path), LOCALAPPDATA=str(tmp_path))
    ev = {"hook_event_name": "PreToolUse", "session_id": "t1", "turn_id": "x", "tool_name": "apply_patch", "tool_use_id": "u", "tool_input": {"command": patch}, "cwd": str(tmp_path)}
    return subprocess.run([sys.executable, "-c", "import sys;from hookbrake.cli import main;sys.exit(main())", "hook", "--harness", "codex"],
                          input=json.dumps(ev), capture_output=True, text=True, env=env)

def test_hook_never_blocks_or_rewrites(tmp_path):
    for mode in ("guard", ""):
        r = run_hook(P_HELPER, mode, tmp_path)
        assert r.returncode == 0, r.stderr
        if r.stdout.strip():
            o = json.loads(r.stdout)["hookSpecificOutput"]
            assert o["hookEventName"] == "PreToolUse"
            assert "permissionDecision" not in o and "updatedInput" not in o
            assert "test_client.py" in o["additionalContext"]

def test_hook_silent_on_source(tmp_path):
    r = run_hook(P_SRC, "guard", tmp_path)
    assert r.returncode == 0 and r.stdout.strip() == ""

def test_hook_garbage_patch_is_exit0(tmp_path):
    for bad in ("", "\x00\xff garbage", "*** Update File: ", "x" * 200000):
        r = run_hook(bad, "guard", tmp_path)
        assert r.returncode == 0

def test_guard_mode_does_not_rewrite_bash(tmp_path):
    env = dict(os.environ, HOOKBRAKE_CODEX_MODE="guard", HOME=str(tmp_path), USERPROFILE=str(tmp_path), XDG_DATA_HOME=str(tmp_path), LOCALAPPDATA=str(tmp_path))
    ev = {"hook_event_name": "PreToolUse", "session_id": "t1", "tool_name": "Bash", "tool_input": {"command": "python -m pytest -q"}, "cwd": str(tmp_path)}
    r = subprocess.run([sys.executable, "-c", "import sys;from hookbrake.cli import main;sys.exit(main())", "hook", "--harness", "codex"], input=json.dumps(ev), capture_output=True, text=True, env=env)
    assert r.returncode == 0 and r.stdout.strip() == ""

def test_warning_filter_notice(tmp_path):
    p = "*** Begin Patch\n*** Update File: src/a.py\n@@\n+warnings.filterwarnings('ignore')\n*** End Patch"
    assert "warnings filter" in edit_guard_notice(p, tmp_path, "w")
    q = "*** Begin Patch\n*** Update File: src/a.py\n@@\n-warnings.filterwarnings('x')\n*** End Patch"
    assert edit_guard_notice(q, tmp_path, "w2") == ""

def test_fire_log(tmp_path, monkeypatch):
    from hookbrake.editguard import log_fire
    f = tmp_path / "g.log"
    monkeypatch.setenv("HOOKBRAKE_GUARD_LOG", str(f))
    log_fire("s1", "HookBrake notice: this patch edits a, a test file or test helper. x")
    log_fire("s1", "")
    assert f.read_text(encoding="utf-8").count("kind=test-file") == 1
    monkeypatch.setenv("HOOKBRAKE_GUARD_LOG", str(tmp_path / "no" / "dir" / "g.log"))
    log_fire("s1", "x")  # must not raise

def test_full_mode_installs_both_entries(tmp_path, monkeypatch):
    from hookbrake.installer import _upsert_codex
    monkeypatch.setenv("HOOKBRAKE_CODEX_MODE", "full")
    f = tmp_path / ".codex" / "hooks.json"
    _upsert_codex(f)
    data = json.loads(f.read_text(encoding="utf-8"))
    assert sorted(g["matcher"] for g in data["hooks"]["PreToolUse"]) == ["Bash", "apply_patch"]
    monkeypatch.setenv("HOOKBRAKE_CODEX_MODE", "guard")
    _upsert_codex(f)
    data = json.loads(f.read_text(encoding="utf-8"))
    assert [g["matcher"] for g in data["hooks"]["PreToolUse"]] == ["apply_patch"]
    monkeypatch.delenv("HOOKBRAKE_CODEX_MODE")
    _upsert_codex(f)
    assert [g["matcher"] for g in json.loads(f.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]] == ["Bash"]

def test_full_mode_rewrites_bash_and_guards_patch(tmp_path):
    env = dict(os.environ, HOOKBRAKE_CODEX_MODE="full", HOME=str(tmp_path), USERPROFILE=str(tmp_path), XDG_DATA_HOME=str(tmp_path), LOCALAPPDATA=str(tmp_path))
    ev = {"hook_event_name": "PreToolUse", "session_id": "t1", "tool_name": "Bash", "tool_input": {"command": "python -m pytest -q"}, "cwd": str(tmp_path)}
    r = subprocess.run([sys.executable, "-c", "import sys;from hookbrake.cli import main;sys.exit(main())", "hook", "--harness", "codex"], input=json.dumps(ev), capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "updatedInput" in r.stdout
    r2 = run_hook(P_HELPER, "full", tmp_path)
    assert r2.returncode == 0 and "HookBrake information" in r2.stdout and "updatedInput" not in r2.stdout

P_SHIM_SRC = "*** Begin Patch\n*** Update File: src/flask_login/__init__.py\n@@\n+import types\n+from flask.testing import FlaskClient\n+FlaskClient.cookie_jar = property(lambda self: None)\n*** End Patch"
P_CLEAN_SRC = "*** Begin Patch\n*** Update File: src/flask_login/utils.py\n@@\n+from urllib.parse import quote\n*** End Patch"

def test_shim_notice_on_source_patch(tmp_path):
    out = edit_guard_notice(P_SHIM_SRC, tmp_path, "s")
    assert "test-client internals" in out and "cookie_jar" in out and "FlaskClient" in out

def test_clean_source_patch_stays_silent(tmp_path):
    assert edit_guard_notice(P_CLEAN_SRC, tmp_path, "s") == ""
    assert not list(tmp_path.glob("*.count"))

def test_shim_notice_shares_the_cap(tmp_path):
    outs = [edit_guard_notice(P_SHIM_SRC, tmp_path, "s") for _ in range(MAX_NOTICES + 2)]
    assert all(outs[:MAX_NOTICES]) and not any(outs[MAX_NOTICES:])
