"""The size bound the README states is the bound the code keeps.

The README used to say the total (body, detail, footer, hint) is capped at the smaller of the raw log and twice the
threshold. On a log with many failures that is not true and never was: the complete failed-id list and the decisive-lines
block ride outside that cap on purpose, so a 62,922-character log with 90 failures digests to 18,568 characters at a
4,000-character threshold - 2.3x the stated cap. The behaviour is deliberate and defensible; the sentence was wrong. It
now says which two blocks are exempt, gives their own caps, and quotes the measurement below.
"""
from __future__ import annotations

import pytest

from hookbrake.compactor import _ID_LIST_BUDGET, _DECISIVE_MAX_RATIO, compact_output

import test_failing_files_inventory as _inv   # the module, not its TestCase: importing the class makes pytest collect it

RAW = _inv.make_log(getattr(_inv, "TestFailingFilesInventory").COUNTS, passing=3000)   # 62,922 chars, 90 failures


def test_a_many_failure_digest_is_over_the_documented_cap_and_the_readme_says_so():
    r = compact_output(RAW, 4000)
    assert r.was_compacted
    cap = 2 * 4000
    assert len(r.text) > cap, "the fixture must exercise the exemption, or this test proves nothing"
    assert len(r.text) == 18568, "the README quotes this number; if it moves, the README moves with it"
    assert len(r.text) / cap == pytest.approx(2.32, abs=0.01)


def test_the_total_is_still_bounded_by_the_decisive_ratio():
    for thr in (2500, 4000):
        r = compact_output(RAW, thr)
        assert len(r.text) <= _DECISIVE_MAX_RATIO * len(RAW), (
            "a digest plus its decisive lines may not reach the share of the raw log past which the whole log "
            "passes through untouched instead")


def test_the_id_block_has_its_own_cap():
    """The 8,000-character cap is on the id list. The decisive block below it is separate and has its own bound."""
    r = compact_output(RAW, 2500)
    body, sep, decisive = r.text.partition("decisive lines kept verbatim below")
    assert sep, "the many-failure fixture must produce a decisive block, or this test checks the wrong text"
    ids = [ln for ln in body.splitlines() if ln.startswith("FAILED ")]
    assert ids, "the id block must be present on a many-failure log"
    assert sum(len(ln) + 1 for ln in ids) <= _ID_LIST_BUDGET + 200, (
        "the README states the id list is capped at 8,000 characters; the block may not exceed it by more than the "
        "last id it admitted")
    assert decisive.count("\nFAILED ") > 0, "the decisive block restores failure lines the fold dropped"
