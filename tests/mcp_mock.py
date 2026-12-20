"""Mock upstream MCP server and typed fixtures for P09 mediation tests.

Nothing here talks to a network or a real host: `MockUpstream` is an in-process object that records every call, so a
test can assert "exactly one upstream invocation" instead of assuming it.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake.mcp_mediation import UpstreamResult  # noqa: E402

MARKER = "MARKER-9f3a"

#: A secret in a format the redactor recognises (AWS-style key id).
AWS_KEY = "AKIAIOSFODNN7EXAMPLE"


class MockUpstream:
    """One upstream MCP server: `results` maps a tool name to a result, a factory, or an exception."""

    def __init__(self, results: Dict[str, Any]) -> None:
        self.results = results
        self.calls: List[Tuple[str, Dict[str, Any], str]] = []

    def call_tool(self, name: str, arguments: Dict[str, Any], invocation_id: str) -> UpstreamResult:
        self.calls.append((name, dict(arguments), invocation_id))
        entry = self.results[name]
        if isinstance(entry, Exception):
            raise entry
        if callable(entry):
            return entry()
        return entry

    @property
    def call_count(self) -> int:
        return len(self.calls)


def pytest_log(chars: int = 40_000) -> str:
    """A realistic failing test log, big enough to compact, with the decisive line inside the failure block."""
    lines = ["============================= test session starts ==============================",
             "platform linux -- Python 3.10.12, pytest-8.2.0", "collected 240 items", ""]
    for i in range(1, 60):
        lines.append("tests/test_bulk_%02d.py ....." % i)
    lines += ["", "=================================== FAILURES ===================================",
              "_______________________________ test_order_totals ________________________________",
              "",
              "    def test_order_totals():",
              "        got = total([1, 2, 3])",
              ">       assert got == 7, 'order total drifted'",
              "E       AssertionError: order total drifted %s missing" % MARKER,
              "E       assert 6 == 7",
              "",
              "tests/test_orders.py:42: AssertionError"]
    for i in range(200):
        lines.append("  filler line %03d %s" % (i, "x" * 120))
    lines += ["", "=========================== short test summary info ============================",
              "FAILED tests/test_orders.py::test_order_totals - AssertionError: order total drifted",
              "========================= 1 failed, 239 passed in 12.34s ========================="]
    text = "\n".join(lines)
    while len(text) < chars:
        text = text.replace("  filler line 000 ", "  filler line 000 %s " % ("y" * 200), 1)
        if len(text) < chars:
            text += "\n" + ("z" * 200)
    return text


def text_result(text: str, *, is_error: bool = False, error_code: Optional[str] = None) -> UpstreamResult:
    return UpstreamResult(content=[{"type": "text", "text": text}], is_error=is_error, error_code=error_code)


def mixed_result(text: str) -> UpstreamResult:
    """A result carrying every content type this module claims to preserve, plus structured content."""
    return UpstreamResult(
        content=[
            {"type": "text", "text": text},
            {"type": "image", "data": "iVBORw0KGgo=", "mimeType": "image/png"},
            {"type": "audio", "data": "UklGRg==", "mimeType": "audio/wav"},
            {"type": "resource_link", "uri": "file:///tmp/fixture.txt", "name": "fixture"},
            {"type": "resource", "resource": {"uri": "file:///tmp/fixture.txt", "text": "hello"}},
        ],
        structured={"total": 6, "expected": 7, "items": [1, 2, 3]},
    )


def unknown_part_result() -> UpstreamResult:
    return UpstreamResult(content=[{"type": "hologram", "payload": "???"}], is_error=False)


def raising_upstream() -> Callable[[], UpstreamResult]:
    def boom() -> UpstreamResult:
        raise RuntimeError("upstream exploded")

    return boom
