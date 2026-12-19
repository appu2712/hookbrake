"""Fixtures are data: their bytes are what the tests compare against.

A Windows checkout rewrote every fixture to CRLF, and eleven tests then compared an LF literal with a CRLF payload and
failed - on the checkout, not in the code. `.gitattributes` pins `* text=auto eol=lf` and marks the fixtures `-text`;
this test is the assertion that the pinning worked, and it fails on any platform where it did not.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def test_no_fixture_has_a_crlf_line_ending():
    offenders = [str(p.relative_to(ROOT)) for p in sorted(FIXTURES.rglob("*"))
                 if p.is_file() and p.suffix in (".txt", ".json", ".log", ".md") and b"\r\n" in p.read_bytes()]
    assert not offenders, "a fixture was checked out with CRLF; .gitattributes should prevent this: " + ", ".join(offenders[:5])


def test_the_attributes_file_pins_lf_and_leaves_fixtures_alone():
    attributes = (ROOT / ".gitattributes").read_text(encoding='utf-8')
    assert "text=auto eol=lf" in attributes
    assert "tests/fixtures/** -text" in attributes
