"""P05: every strategy that can replace a payload states its preservation level in one place, and the table is checked.

A table nobody validates rots. This test reads docs/audit/preservation-levels.md and asserts that every strategy the
code can produce has a row, and that every row's level is one of the four the code defines.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import candidate, diagnostics, shapes  # noqa: E402

DOC = Path(__file__).resolve().parents[1] / "docs" / "audit" / "preservation-levels.md"
LEVELS = {candidate.LEXICAL, candidate.ARTIFACT, candidate.DIAGNOSTIC, candidate.LOSSY,
          candidate.STATED_OMISSION}


def _rows():
    text = DOC.read_text(encoding='utf-8')
    rows = {}
    for line in text.splitlines():
        if not line.startswith("| `"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        for name in re.findall(r"`([^`]+)`", cells[0]):
            rows[name] = cells[1].strip("` ")
    return rows


def test_the_doc_exists_and_declares_only_known_levels():
    rows = _rows()
    assert rows, "the preservation table has no strategy rows"
    unknown = {k: v for k, v in rows.items() if v not in LEVELS and v not in ("byte-exact", "n/a")}
    assert not unknown, f"rows declare levels the code does not define: {unknown}"


def test_every_diagnostic_strategy_has_a_row():
    log = ("============================= test session starts =============================\n"
           "tests/test_m.py::test_a ____\nE   assert 1 == 2\ntests/test_m.py:3: AssertionError\n"
           "=========================== short test summary info ===========================\n"
           "FAILED tests/test_m.py::test_a - AssertionError\n1 failed in 0.1s\n")
    names = {n for n, _ in diagnostics.candidates(log)}
    rows = _rows()
    missing = names - set(rows)
    assert not missing, f"strategies with no stated preservation level: {sorted(missing)}"


def test_every_shape_has_a_row():
    rows = _rows()
    missing = set(shapes.SHAPE_PRESERVATION) - set(rows)
    assert not missing, f"shapes with no stated level: {sorted(missing)}"
    for shape, level in shapes.SHAPE_PRESERVATION.items():
        assert rows[shape] == level, f"{shape} declares {level} in code and {rows[shape]} in the table"
