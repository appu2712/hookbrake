"""Audit finding C18: adding an honest test raised a notice that read as suspicion.

The notice is non-blocking and fires once per path, which was already right. What was wrong was the wording: it read
as an accusation against any test edit, on exactly the tasks where adding a test is the correct work.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake.editguard import edit_guard_notice  # noqa: E402

HONEST = """*** Begin Patch
*** Add File: tests/test_new_feature.py
+def test_the_new_parser_keeps_numeric_lexemes():
+    assert compact_json('{"price": 1.5000}') == '{"price":1.5000}'
*** End Patch
"""


def test_C18_adding_a_test_is_described_as_information_not_suspicion(tmp_path):
    note = edit_guard_notice(HONEST, tmp_path, "s1")
    assert note, "the notice should still fire so the reader knows a test file changed"
    assert note.startswith("HookBrake information:")
    assert "is normal work" in note
    for accusation in ("do not ship it", "you must not", "suspicious"):
        assert accusation not in note.lower()


def test_C18_the_notice_names_the_one_pattern_to_avoid(tmp_path):
    note = edit_guard_notice(HONEST, tmp_path, "s1")
    assert "changing tests only to make a failing suite pass" in note
    assert "fix the code under test" in note


def test_C18_the_notice_is_still_once_per_path(tmp_path):
    assert edit_guard_notice(HONEST, tmp_path, "s1")
    assert edit_guard_notice(HONEST, tmp_path, "s1") == ""
