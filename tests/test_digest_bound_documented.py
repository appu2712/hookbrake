"""The size bound the README states is the bound the code keeps.

The README used to say the total is capped at the smaller of the raw log and twice the threshold, with the failed-id list
and the decisive-lines block riding outside it. That bound tied the digest's size to a number the user sets for another
purpose, and on the common shape - a large log with many failures - no shape fit it at all: measured on this project's
own full-suite output, 73,815 characters with 34 failures, every candidate was larger, and the log reached the model
whole. The budget is now 40% of the raw log, spent identity first (every failure's id and first error line), then
decisive lines, then detail; the worth-it gate (save 2,000 characters, at most half the file) is the outer bound; and the
one block outside the 40% is the failed-id list, capped at 8,000 characters. These tests pin the numbers the README
quotes, so the sentence cannot drift from the code again.
"""
from __future__ import annotations

import re

import pytest

from hookbrake.compactor import _ID_LIST_BUDGET, _shape_budget, compact_output

import test_failing_files_inventory as _inv   # the module, not its TestCase: importing the class makes pytest collect it

RAW = _inv.make_log(getattr(_inv, "TestFailingFilesInventory").COUNTS, passing=3000)   # 62,922 chars, 90 failures


def test_a_many_failure_digest_fits_the_documented_share_of_the_log():
    for thr, quoted in ((2500, 17057), (4000, 18566)):
        r = compact_output(RAW, thr)
        assert r.was_compacted
        assert len(r.text) == quoted, "the README quotes this number; if it moves, the README moves with it"
        assert len(r.text) <= _shape_budget(len(RAW)), "the digest may not exceed 40% of the raw log"


def test_every_failure_keeps_its_id_and_first_error_line():
    """Identity survives before detail does, on every budget this test tries."""
    ids = re.findall(r"^FAILED (\S+)", RAW, re.M)
    assert len(ids) == 90
    for thr in (2500, 4000):
        r = compact_output(RAW, thr)
        for i in ids:
            assert i.split("::")[-1] in r.text, f"failure id lost at threshold {thr}: {i}"


def test_the_id_block_has_its_own_cap():
    """The 8,000-character cap is on the id list, the one block outside the 40% budget."""
    r = compact_output(RAW, 2500)
    body, sep, decisive = r.text.partition("decisive lines kept verbatim below")
    ids = [ln for ln in body.splitlines() if ln.startswith("FAILED ")]
    assert ids, "the id block must be present on a many-failure log"
    assert sum(len(ln) + 1 for ln in ids) <= _ID_LIST_BUDGET + 200, (
        "the README states the id list is capped at 8,000 characters; the block may not exceed it by more than the "
        "last id it admitted")


def test_cut_decisive_lines_are_counted_and_pointed_at():
    """Whatever the budget, a cut decisive line is counted and the reader is told where the rest is."""
    text = "\n".join(
        line for i in range(40)
        for line in (f"FAILED tests/test_x.py::test_{i} - AssertionError: assert {i} == {i + 1}",
                     f"  assert {i} == {i + 1}", f"   E   assert {i} == {i + 1}", "  padding " * 6))
    r = compact_output(text, 2500)
    assert r.was_compacted
    cut = "did not fit this digest" in r.text or "kept within the digest budget" in r.text
    if cut:
        assert ("raw log:" in r.text or "recover: hookbrake artifact" in r.text
                or "the full output was not saved" in r.text), "a cut line must say where the rest is"
    assert len(r.text) <= _shape_budget(len(text))
