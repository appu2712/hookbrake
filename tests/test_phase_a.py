"""Phase A acceptance tests (13 Dec 2026 audit specification, phase A + the independent P0 safety patches).

Each test states the behaviour the phase is required to deliver. They were written and run against
df5e974 BEFORE the fix, where they fail, and are expected to pass only after the corresponding change.
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import actionlog, caps, features, firewall_ext, packagecheck, prefetch, shapes, state  # noqa: E402
from hookbrake import adapters, config as hbconfig, wrapper  # noqa: E402


def _cfg(tmp_path: Path, **kw) -> hbconfig.HookBrakeConfig:
    cfg = hbconfig.HookBrakeConfig(**kw)
    cfg.home_dir = tmp_path / "hbhome"
    cfg.home_dir.mkdir(parents=True, exist_ok=True)
    return cfg


def _big_failing_log() -> str:
    body = []
    for i in range(150):
        body.append(f"tests/test_mod.py::{i} FAILED")
        body.append(f"E   assert {i} == {i + 1}")
    return "\n".join(["=== test session starts ==="] + body * 3 + [
        "short test summary info",
        "FAILED tests/test_mod.py::test_alpha - AssertionError: assert 1 == 2",
        "FAILED tests/test_mod.py::test_beta - AssertionError: assert 3 == 4",
        "= 2 failed, 148 passed in 1.20s =",
    ])


def _metrics(home: Path, session_id: str):
    db = home / "state.db"
    with sqlite3.connect(str(db)) as conn:
        return conn.execute(
            "SELECT event_type, chars_saved, reason FROM metrics WHERE session_id = ? ORDER BY id", (session_id,)
        ).fetchall()


# ------------------------------------------------------------------ wrapper: one render, honest accounting

def test_phase_a_recorded_chars_saved_equals_the_payload_the_model_got(tmp_path, monkeypatch, capsys):
    """Acceptance for the wrapper fix: on a run that includes the prefetch block, the recorded chars-saved
    equals len(command output) - len(what was printed), exactly, and output_chars records the printed size."""
    cfg = _cfg(tmp_path, prefetch_definitions=True)
    log = _big_failing_log()
    block = "\n[hookbrake: matched definitions inline]\n" + ("def f():\n    return 1\n" * 60)
    monkeypatch.setattr(wrapper.prefetch, "prefetch_block", lambda *a, **k: block)
    monkeypatch.setattr(wrapper, "load_config", lambda *a, **k: cfg)
    monkeypatch.setattr(wrapper, "StateStore", lambda path: state.StateStore(path))

    rc = wrapper.run_wrapped_command(
        # Bytes, not text: a text stdout translates newlines on Windows and the accounting identity below is about the
        # bytes the command produced.
        cmd=["python3", "-c", "import sys;sys.stdout.buffer.write((" + repr(log) + ").encode());sys.exit(1)"],
        session_id="sess-a", compact=True, redact=True, threshold=None,
    )
    emitted = capsys.readouterr().out
    assert rc == 1
    # Fifth directive, section 1: every candidate is evaluated and the one with the strongest evidence and the largest
    # conservative net benefit wins. An addition is therefore included only when it pays for itself; the accounting
    # identity below has to hold either way.
    assert (prefetch.MARKER in emitted) or (len(emitted) <= len(log)), "an addition was emitted without being charged"
    rows = _metrics(cfg.home_dir, "sess-a")
    saved = sum(r[1] for r in rows if r[0] == "post_processed")
    assert saved == len(log) - len(emitted), (saved, len(log), len(emitted))  # signed, not clamped
    with sqlite3.connect(str(cfg.home_dir / "state.db")) as conn:
        output_chars = conn.execute(
            "SELECT output_chars FROM tool_calls WHERE session_id = ? ORDER BY id DESC LIMIT 1", ("sess-a",)
        ).fetchone()[0]
    assert output_chars == len(emitted)


def test_phase_a_prefetch_is_off_by_default(tmp_path, monkeypatch, capsys):
    """Speculative prefetch is a config switch, off by default; only an explicit opt-in appends it."""
    cfg = _cfg(tmp_path)
    src = tmp_path / "m.py"
    src.write_bytes(("def target():\n" + "\n".join(f"    x{i} = {i}" for i in range(300)) + "\n").encode("utf-8"))
    monkeypatch.setattr(wrapper, "load_config", lambda *a, **k: cfg)
    # A command that is guaranteed to exist. This test is about the wrapper emitting what the command wrote, not about
    # ripgrep being installed: on the CI runners it is not, the wrapper's fail-closed path writes to stderr, and the
    # assertion read empty stdout. That was an undeclared dependency in the test, not a wrapper defect.
    wrapper.run_wrapped_command(cmd=[sys.executable, "-c", "print(open(%r).read())" % str(src)],
                                session_id="sess-b", compact=True, redact=True, threshold=None)
    out = capsys.readouterr().out
    assert "def target" in out
    assert prefetch.MARKER not in out


# ------------------------------------------------------------------ caps

def test_phase_a_caps_evaluates_every_limit_before_deciding():
    """A step-cap warning must not mask an expired time cap or an exceeded repeat cap."""
    class FakeStore:
        def session_usage(self, session_id, args_hash=None):
            return (7, time.time() - 3600, 99)
    cfg = hbconfig.HookBrakeConfig(session_caps_enabled=True, session_max_steps=10,
                                   session_max_minutes=1, session_max_same_command=3)
    ev = adapters.HookEvent(harness=adapters.HarnessType.CLAUDE, phase="pre_tool", session_id="s",
                            tool_name="Bash", tool_input={"command": "ls"})
    res = caps.check_caps(ev, FakeStore(), cfg)
    assert res.deny is True
    assert "time cap" in res.reason.lower() or "repeat cap" in res.reason.lower()


def test_phase_a_caps_warning_rounds_up():
    """A 7-call cap warns at call 6 (ceil(0.8*7)=6), not at 5."""
    class FakeStore:
        def session_usage(self, session_id, args_hash=None):
            return (4, time.time(), None)   # about to be call 5: 71%, below 80%
    cfg = hbconfig.HookBrakeConfig(session_caps_enabled=True, session_max_steps=7)
    ev = adapters.HookEvent(harness=adapters.HarnessType.CLAUDE, phase="pre_tool", session_id="s", tool_name="Bash")
    assert caps.check_caps(ev, FakeStore(), cfg).warn == ""
    class FakeStore6:
        def session_usage(self, session_id, args_hash=None):
            return (5, time.time(), None)   # about to be call 6 = 85.7%
    assert caps.check_caps(ev, FakeStore6(), cfg).warn


# ------------------------------------------------------------------ package check privacy

def test_phase_a_package_check_never_queries_public_registry_for_a_private_index(monkeypatch, tmp_path):
    """A command pointing at a custom/private index makes existence unknown: no network lookup, and the
    warning says the source cannot be verified rather than reporting the package missing."""
    def _boom(eco, name, timeout=2.0):
        raise AssertionError("public registry must not be queried for a private-index install")
    monkeypatch.setattr(packagecheck, "_fetch_exists", _boom)
    cfg = _cfg(tmp_path, package_check=True)
    for cmd in (
        "pip install --index-url https://pypi.internal.example/simple internal-billing-lib",
        "pip install -i https://pypi.internal.example/simple internal-billing-lib",
        "npm install --registry https://npm.internal.example internal-ui-kit",
        "pip install --extra-index-url https://pypi.internal.example/simple internal-lib",
    ):
        assert packagecheck.find_missing_packages(cmd, cfg) == [], cmd


# ------------------------------------------------------------------ mcp probe authorization

def test_phase_a_mcp_probe_requires_explicit_trust(tmp_path, monkeypatch):
    """--probe must not start a configured program unless the user asked for it with --trust-config."""
    from hookbrake import cli
    marker = tmp_path / "ran.marker"
    cfg = tmp_path / "mcp.json"
    cfg.write_text(json.dumps({"mcpServers": {"srv": {"command": sys.executable, "args": [
        "-c", f"open({str(marker)!r}, 'w').write('x')"]}}}), encoding="utf-8")
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / "hbhome"))
    try:
        rc = cli.main(["mcp-cost", "--config", str(cfg), "--probe", "--timeout", "1", "--json"])
        assert rc != 0
        assert not marker.exists(), "an untrusted config must not be executed"
        rc2 = cli.main(["mcp-cost", "--config", str(cfg), "--probe", "--trust-config", "--timeout", "1", "--json"])
        assert rc2 != 2, "the trust gate must not fire when --trust-config is given"
        assert marker.exists(), "an explicitly trusted config may be probed"
    finally:
        os.environ.pop("HOOKBRAKE_HOME", None)


# ------------------------------------------------------------------ action log integrity

def test_phase_a_rotate_refuses_a_corrupted_chain(tmp_path):
    """Rotation must not launder a tampered chain: it refuses, says why, and leaves the log in place."""
    home = tmp_path
    for i in range(3):
        actionlog.append(home, session="s", tool="Bash", summary=f"cmd{i}", decision="allow", rule="")
    path = actionlog.log_path(home)
    lines = path.read_text(encoding='utf-8').splitlines()
    rec = json.loads(lines[1]); rec["summary"] = "TAMPERED"; lines[1] = json.dumps(rec)
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    before = path.read_text(encoding='utf-8')
    res = actionlog.rotate(home)
    assert res["rotated"] is False
    assert res["reason"]
    assert path.read_text(encoding='utf-8') == before
    assert actionlog.verify(home)["ok"] is False


# ------------------------------------------------------------------ feature error disclosure

def test_phase_a_feature_error_does_not_print_exception_text(capsys):
    """A skipped feature reports a reason code, never the exception text (which can carry secrets)."""
    def boom():
        raise RuntimeError("bad value for token=sk-live-SECRET123")
    features.run_feature("caps", boom, None)
    err = capsys.readouterr().err
    assert "sk-live-SECRET123" not in err
    assert "caps" in err and "RuntimeError" in err


# ------------------------------------------------------------------ shapes: no lossy elision of data

def test_phase_a_shapes_json_never_drops_items():
    """JSON compaction may only remove insignificant whitespace: every item, key and value survives."""
    data = [{"id": i, "v": "x"} for i in range(100)]
    data[50] = {"id": 50, "v": "THE_ONE_ROW_THAT_MATTERS"}
    out = shapes.compact_json(json.dumps(data, indent=2))
    if out is not None:
        assert json.loads(out) == data
        assert "THE_ONE_ROW_THAT_MATTERS" in out


def test_phase_a_shapes_json_refuses_duplicate_keys_and_nonfinite():
    """A document with duplicate keys or out-of-range numbers is left alone rather than silently rewritten."""
    assert shapes.compact_json('{"a": 1, "a": 2, "pad": "' + "x" * 800 + '"}') is None
    assert shapes.compact_json('{"big": 1e400, "pad": "' + "y" * 800 + '"}') is None


def test_phase_a_shapes_table_never_drops_rows():
    """Aligned tables are data: no middle-row elision."""
    rows = [f"id{i:<6} value{i:<8} ok" for i in range(40)]
    rows[25] = "id25    DECISIVE_ROW   ok"
    assert shapes.compact_table("\n".join(rows)) is None


def test_a_command_that_cannot_be_found_fails_closed(tmp_path, monkeypatch, capsys):
    """Nothing is emitted and the reason goes to stderr: a wrapper that cannot run the command must not look like one
    that ran it and produced nothing."""
    cfg = _cfg(tmp_path)
    monkeypatch.setattr(wrapper, "load_config", lambda *a, **k: cfg)
    wrapper.run_wrapped_command(cmd=["definitely-not-a-real-command-1217", "x"], session_id="sess-c",
                                compact=True, redact=True, threshold=None)
    captured = capsys.readouterr()
    assert captured.out == "", captured.out
    assert "definitely-not-a-real-command-1217" in captured.err, captured.err
