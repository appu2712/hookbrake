"""P12: the acceptance matrix is generated from the parser, and every command the code has appears in it."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "audit" / "p12-acceptance-matrix.md"


def test_the_doc_lists_every_command_the_parser_has():
    sys.path.insert(0, str(ROOT / "src"))
    from hookbrake.cli import build_parser
    import argparse

    names = set()
    parser = build_parser()

    def walk(p, prefix=""):
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                for name, sub in action.choices.items():
                    names.add(prefix + name)
                    walk(sub, prefix + name + " ")

    walk(parser)
    text = DOC.read_text(encoding='utf-8')
    missing = [n for n in sorted(names) if f"`{n}`" not in text]
    assert not missing, f"commands missing from the matrix: {missing}"


def test_the_matrix_records_the_carry_forward_changes():
    text = DOC.read_text(encoding='utf-8')
    for needle in ("hookbrake retrieve", "recovery_pointer", "Gemini post-tool compaction"):
        assert needle in text, f"carry-forward row missing: {needle}"


def test_the_matrix_names_the_voided_comparisons():
    text = DOC.read_text(encoding='utf-8')
    assert "diagnostic-engine" in text and "template-factoring" in text
    assert "diagnostics-templates" in text


def test_the_matrix_states_what_is_blocked():
    text = DOC.read_text(encoding='utf-8')
    assert "BLOCKED, not claimed" in text
    assert "Windows and macOS" in text
