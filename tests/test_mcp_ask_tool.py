"""hookbrake_ask as an MCP tool: the delivery channel that does not depend on the model noticing a hint."""
from __future__ import annotations

from pathlib import Path

import pytest

from hookbrake import bench_multi, mcp_server


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path / ".hb-home"))
    task = bench_multi.task_by_name("multi-dependency")
    for rel, content in task.files:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    return tmp_path


def test_the_tool_is_listed_with_a_read_only_annotation():
    names = [t["name"] for t in mcp_server.TOOLS]
    assert "hookbrake_ask" in names
    tool = next(t for t in mcp_server.TOOLS if t["name"] == "hookbrake_ask")
    assert tool["annotations"]["readOnlyHint"] is True
    assert tool["inputSchema"]["required"] == ["query"]


def test_it_answers_and_reports_freshness(repo):
    got = mcp_server._tool_ask({"query": "what breaks if sign changes", "root": str(repo)})
    assert got["found"] is True
    assert "direct:" in got["text"]
    assert got["freshness"]
    assert got["files_consulted"] > 0


def test_a_missing_query_is_an_error_not_a_crash(repo):
    assert mcp_server._tool_ask({})["error"] == "query_required"


def test_a_bad_root_is_an_error_not_a_crash():
    assert mcp_server._tool_ask({"query": "callers of x", "root": "/nonexistent-root-xyz"})["error"] == "root_not_a_directory"
