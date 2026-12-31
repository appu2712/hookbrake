"""Every note in a digest has to be true of the bytes printed around it.

Measured on a real 153,740-character Codex log: the failure block printed 29 of the 40 FAILED lines and said "the rest
are only in the raw log", and then the decisive-lines block printed the other 11 a few lines further down. The digest
kept the content and misdescribed it, which is the failure mode this product exists to remove. The block now states a
count, which stays true whatever a later block adds, and the raw-log hint is emitted only when something is genuinely
missing.
"""
from __future__ import annotations

import re

from hookbrake.compactor import compact_output


def _verify_log(n_ok: int = 3600, every: int = 89) -> str:
    """A log shaped like the real one: mostly passing lines, a FAILED line every `every` lines, one summary."""
    lines = []
    for i in range(1, n_ok + 1):
        if i % every == 0:
            lines.append(f"FAILED R{i:04d} published={i * 131} charged={i * 131 - 7} difference=7")
        else:
            lines.append(f"ok   R{i:04d} published={i * 132} charged={i * 132}")
    lines.append(f"checked {n_ok} codes, {n_ok // every} disagree")
    return "\n".join(lines)


def _digest(text: str, tmp_path, **kw):
    return compact_output(text, threshold_chars=kw.pop("threshold_chars", 2500),
                          artifacts_dir=tmp_path, pointer_mode="handle", **kw)


def test_all_failures_shown_is_said_as_all_not_as_the_rest_being_elsewhere(tmp_path):
    text = _verify_log()
    res = _digest(text, tmp_path)
    assert res.was_compacted
    ids = re.findall(r"FAILED (R\d+)", text)
    assert len(ids) == 40
    assert all(i in res.text for i in ids), "every failure id must survive"
    # The defect: a claim that the unlisted ones are only in the raw log, printed above a block that lists them.
    assert "only in the raw log" not in res.text
    assert "all 40 are printed below" in res.text or re.search(r"this block prints \d+ of 40", res.text)
