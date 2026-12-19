"""Behavioural tests for the stated-omission level: a compacted table must say how many rows it left out.

Supervisor decision: a fixed-width table is not machine-readable in the way JSON is - a parser cannot recover a row
that was dropped - so the requirement is disclosure rather than a guard. The payload states the count and the recovery
route, and the controller refuses a table candidate that leaves rows out without stating them.

Columns, as for the JSON guard: positive trigger, negative control, disabled state, config precedence, failure path.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import controller as ctl  # noqa: E402
from hookbrake.compactor import compact_output, table_like, table_row_like  # noqa: E402
from hookbrake.retrieval import read as read_handle, search_dirs  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
PS = (FIXTURES / "holdout2" / "table_ps_aux.txt").read_text(encoding='utf-8')
PODS = (FIXTURES / "holdout2" / "table_kubectl_pods.txt").read_text(encoding='utf-8')
LOG = (FIXTURES / "noisy_pytest_1fail59pass.txt").read_text(encoding='utf-8')
STATED = re.compile(r"\[hookbrake: (\d+) of (\d+) table rows left out of this view; all recoverable with handle (hb-[0-9a-f]+)\]")


# -- positive trigger ----------------------------------------------------------------------------------------------
def test_a_compacted_table_states_the_row_count_and_the_route(tmp_path):
    for name, text in (("ps", PS), ("pods", PODS)):
        res = compact_output(text, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle")
        assert res.was_compacted, name
        assert res.preservation == "stated-omission", name
        m = STATED.search(res.text)
        assert m, f"{name}: no stated omission in the payload"
        omitted, total, handle = int(m.group(1)), int(m.group(2)), m.group(3)
        assert omitted > 0 and total >= omitted
        assert handle == res.handle
        assert read_handle(handle, search_dirs(tmp_path)) == text, "the stated route must actually resolve"


def test_the_stated_count_matches_the_rows_actually_missing(tmp_path):
    res = compact_output(PODS, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle")
    m = STATED.search(res.text)
    omitted, total = int(m.group(1)), int(m.group(2))
    rows_in = table_like(PODS)["rows"]
    rows_out = sum(1 for ln in res.text.splitlines() if ln.strip() and table_row_like(ln))
    assert total == rows_in
    assert omitted == rows_in - rows_out, "the stated count must be the arithmetic a reader can check"


def test_the_controller_accepts_a_stated_table(tmp_path):
    out = ctl.decide(PODS, artifacts_dir=tmp_path)
    assert out.action == "choose" and out.strategy == "compactor"
    assert STATED.search(out.payload)
    assert out.emitted == PODS, "shadow mode still emits the baseline"


# -- negative control ----------------------------------------------------------------------------------------------
def test_a_log_is_not_treated_as_a_table(tmp_path):
    assert table_like(LOG) is None
    res = compact_output(LOG, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle")
    assert "table rows left out" not in res.text


def test_a_timestamped_log_with_two_space_gaps_is_not_a_table():
    log = ("2026-12-15 10:00:00 INFO  started\n2026-12-15 10:00:01 INFO  ready\n"
           "2026-12-15 10:00:02 WARN  slow\n2026-12-15 10:00:03 INFO  done\n")
    assert table_like(log) is None


def test_a_short_table_under_the_threshold_is_untouched(tmp_path):
    small = "NAME  STATUS  AGE\n" + "".join("pod-%d  Running  %dh\n" % (i, i) for i in range(5))
    res = compact_output(small, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle")
    assert res.was_compacted is False and res.text == small


# -- disabled state ------------------------------------------------------------------------------------------------
def test_with_no_artifact_store_a_table_passes_through_rather_than_hiding_rows(tmp_path):
    """Without a store there is nothing to recover from, so the omission cannot be stated and must not happen."""
    res = compact_output(PODS, threshold_chars=4000, artifacts_dir=None, pointer_mode="handle")
    assert res.was_compacted is False
    assert res.text == PODS
    assert res.strategy == "table_omission_unrecoverable_passthrough"


# -- config precedence ---------------------------------------------------------------------------------------------
def test_the_statement_is_independent_of_the_shapes_switch(tmp_path):
    """Disclosure is a preservation requirement, not an optional shape: both settings must state it."""
    for shapes in (False, True):
        res = compact_output(PODS, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="handle", shapes=shapes)
        assert res.preservation == "stated-omission", shapes
        assert STATED.search(res.text), shapes


def test_the_statement_survives_path_pointer_mode_too(tmp_path):
    res = compact_output(PODS, threshold_chars=4000, artifacts_dir=tmp_path, pointer_mode="path")
    assert res.preservation == "stated-omission"
    assert STATED.search(res.text)


# -- failure paths -------------------------------------------------------------------------------------------------
def test_a_table_candidate_that_hides_rows_is_refused_by_the_controller(tmp_path, monkeypatch):
    real = ctl._build

    def hiding(name, text, artifacts_dir, threshold_chars, shapes=False):
        payload, handle, preservation = real(name, text, artifacts_dir, threshold_chars, shapes)
        if name == "compactor" and payload is not None:
            stripped = STATED.sub("", payload)
            return stripped, handle, preservation
        return payload, handle, preservation

    monkeypatch.setattr(ctl, "_build", hiding)
    out = ctl.decide(PODS, artifacts_dir=tmp_path)
    assert out.action == "decline", out.reasons
    assert any("does not state the count" in str(r.get("why", "")) for r in out.rejected), out.rejected


def test_a_stated_table_whose_artifact_is_gone_is_refused(tmp_path):
    """The statement is only honest while the artifact it names still holds the original."""
    out = ctl.decide(PODS, artifacts_dir=tmp_path)
    assert out.action == "choose"
    payload = out.payload
    handle = STATED.search(payload).group(3)
    for p in tmp_path.iterdir():
        p.unlink()
    check = ctl._verify(payload, PODS, "compactor", handle, tmp_path, "declared-class-with-count", "stated-omission")
    assert check["verified"] is False, check
    assert "stored original is missing" in check["note"]
