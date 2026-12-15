"""P04 / register finding D1: the model-facing retrieve is bounded, the operator export is explicit.

D1 was that `retrieve` printed the whole stored artifact while `artifact` was bounded: the recovery route the pointer
offers handed the model the entire raw log, which is the cost the compaction existed to avoid. The window is now the
default, the total is always reported, the continuation is exact, and `--full` is the operator path.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import cli, retrieval  # noqa: E402

BODY = "".join(f"line {i:05d} of a long log\n" for i in range(2000))  # ~48k chars


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    art = tmp_path / "artifacts"
    art.mkdir()
    (art / "abcdef012345.log").write_text(BODY, encoding="utf-8")
    return tmp_path


def _run(argv, capsys):
    code = cli.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


def test_the_default_window_is_bounded_and_reports_the_total(home, capsys):
    code, out, err = _run(["retrieve", "hb-abcdef012345"], capsys)
    assert code == 0
    assert len(out) == retrieval.DEFAULT_LIMIT_CHARS
    assert f"of {len(BODY):,}" in err
    assert "--offset" in err and "--full" in err


def test_pagination_is_exact_and_loses_nothing(home, capsys):
    seen = []
    offset = 0
    for _ in range(10):
        code, out, err = _run(["retrieve", "hb-abcdef012345", "--offset", str(offset), "--limit", "5000"], capsys)
        assert code == 0
        seen.append(out)
        if "Continue with" not in err:
            break
        offset += len(out)
    assert "".join(seen) == BODY, "the windows did not reconstruct the stored text exactly"


def test_full_is_explicit_and_complete(home, capsys):
    code, out, _err = _run(["retrieve", "hb-abcdef012345", "--full"], capsys)
    assert code == 0 and out == BODY


def test_json_window_reports_total_and_continuation(home, capsys):
    code, out, _err = _run(["retrieve", "hb-abcdef012345", "--limit", "100", "--json"], capsys)
    assert code == 0
    data = json.loads(out)
    assert data["chars"] == len(BODY)
    assert data["next_offset"] == 100
    assert len(data["text"]) == 100


def test_a_handle_that_could_escape_the_store_is_refused(home, capsys):
    for bad in ("../../etc/passwd", "hb-../../etc/passwd", "hb-abc/../def"):
        code, _out, err = _run(["retrieve", bad], capsys)
        assert code == 2, f"{bad} was not refused"
        assert "not a hookbrake handle" in err


def test_a_symlink_in_the_store_is_not_followed(home, capsys):
    link = home / "artifacts" / "deadbeef0001.log"
    os.symlink("/etc/passwd", link)
    code, _out, err = _run(["retrieve", "hb-deadbeef0001"], capsys)
    assert code == 1, "a symlink was served"
    assert "No stored output" in err


def test_a_missing_artifact_says_so_and_exits_nonzero(home, capsys):
    code, _out, err = _run(["retrieve", "hb-000000000000"], capsys)
    assert code == 1
    assert "No stored output" in err


def test_an_artifact_that_is_not_utf8_does_not_crash_the_reader(home, capsys):
    (home / "artifacts" / "ffffffffffff.log").write_bytes(b"ok\xff\xfe bad bytes\n")
    code, out, _err = _run(["retrieve", "hb-ffffffffffff", "--full"], capsys)
    assert code == 0
    assert "bad bytes" in out


def test_a_redacted_artifact_returns_the_redacted_text(home, capsys):
    """The store holds security-processed bytes, so the recovery route cannot hand back a secret the log had."""
    (home / "artifacts" / "111111111111.log").write_text(
        "token=<REDACTED:OPENAI_KEY:977b7e>\n", encoding="utf-8")
    code, out, _err = _run(["retrieve", "hb-111111111111", "--full"], capsys)
    assert code == 0
    assert "<REDACTED:OPENAI_KEY" in out
    assert "sk-" not in out


def test_an_invalid_window_is_refused_rather_than_guessed(home, capsys):
    code, _out, err = _run(["retrieve", "hb-abcdef012345", "--limit", "0"], capsys)
    assert code == 2
    assert "invalid window" in err


def test_a_window_above_the_cap_is_refused_and_points_at_full(home, capsys):
    code, _out, err = _run(["retrieve", "hb-abcdef012345", "--limit", str(retrieval.MAX_LIMIT_CHARS + 1)], capsys)
    assert code == 2
    assert "window too large" in err and "--full" in err


def test_an_offset_past_the_end_returns_nothing_rather_than_wrapping(home, capsys):
    code, out, err = _run(["retrieve", "hb-abcdef012345", "--offset", str(len(BODY) + 10)], capsys)
    assert code == 0
    assert out == ""
    assert "of" in err


def test_a_cancelled_read_exits_cleanly(home, capsys, monkeypatch):
    def _boom(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "read_handle_window", _boom)
    code, _out, err = _run(["retrieve", "hb-abcdef012345"], capsys)
    assert code == 130
    assert "cancelled" in err
