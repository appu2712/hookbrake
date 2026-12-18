"""Fifth directive, section 8: the artifact index behind the event-bounded views.

The property that matters is not that a view exists but that it is exact: a bounded view comes out of the stored bytes,
an artifact that changed underneath is refused rather than served, and one session's artifact is not served to another.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import artifacts as A  # noqa: E402
from hookbrake import diagnostics as d  # noqa: E402
from conftest import same_path, same_paths  # noqa: E402

LOG = """=== test session starts ===
_________________________________ test_alpha __________________________________
>       assert compute(2) == 4
E       assert 3 == 4
tests/test_mod.py:12: AssertionError
_________________________________ test_beta ___________________________________
>       assert compute(3) == 9
E       assert 8 == 9
tests/test_mod.py:20: AssertionError
"""


@pytest.fixture()
def store(tmp_path):
    adir = tmp_path / "artifacts"
    adir.mkdir()
    path = adir / "hb-deadbeef.log"
    path.write_text(LOG, encoding="utf-8")
    A.index_artifact(adir, "hb-deadbeef", path, LOG, session_id="s1", workspace="/repo", command="pytest",
                     events=d.parse(LOG), parser="pytest")
    return adir, path


def test_full_retrieval_is_byte_exact(store):
    adir, _path = store
    assert A.retrieve(adir, "hb-deadbeef", mode="full") == LOG


def test_errors_view_lists_only_the_failures(store):
    adir, _ = store
    out = A.retrieve(adir, "hb-deadbeef", mode="errors")
    assert "test_alpha" in out and "test_beta" in out
    assert "test session starts" not in out


def test_event_view_returns_the_event_with_its_context(store):
    adir, _ = store
    out = A.retrieve(adir, "hb-deadbeef", mode="event", event_id="test_alpha", context=2)
    assert "test_alpha" in out
    assert "E       assert 3 == 4" in out, "the event's own assertion line must be in the window"
    assert same_path("tests/test_mod.py:12", out)


def test_test_view_matches_by_identity_substring(store):
    adir, _ = store
    assert "test_beta" in A.retrieve(adir, "hb-deadbeef", mode="test", test_id="beta")


def test_search_view_reports_line_numbers(store):
    adir, _ = store
    out = A.retrieve(adir, "hb-deadbeef", mode="search", query="tests/test_mod.py:20")
    assert out.split(":", 1)[0].isdigit(), out


def test_lines_view_returns_the_requested_range(store):
    adir, _ = store
    assert A.retrieve(adir, "hb-deadbeef", mode="lines", lines=(1, 1)) == "=== test session starts ==="


def test_a_changed_artifact_is_refused(store):
    adir, path = store
    path.write_text(LOG.replace("test_beta", "test_other"), encoding="utf-8")
    with pytest.raises(A.ArtifactError) as exc:
        A.retrieve(adir, "hb-deadbeef", mode="full")
    assert "does not match its recorded hash" in str(exc.value)


def test_another_session_is_refused_unless_explicitly_allowed(store):
    adir, _ = store
    with pytest.raises(A.ArtifactError):
        A.retrieve(adir, "hb-deadbeef", mode="full", session_id="s2")
    assert A.retrieve(adir, "hb-deadbeef", mode="full", session_id="s2", allow_cross_session=True) == LOG
    assert A.retrieve(adir, "hb-deadbeef", mode="full", session_id="s1") == LOG


def test_an_unknown_handle_is_an_error_not_an_empty_string(store):
    adir, _ = store
    with pytest.raises(A.ArtifactError):
        A.retrieve(adir, "hb-00000000", mode="full")


def test_stats_reports_what_a_retrieval_would_cost(store):
    adir, _ = store
    st = A.stats(adir, "hb-deadbeef")
    assert st["events"] == 2 and st["failing"] == 2 and st["bytes"] > 0 and st["parser"] == "pytest"


def test_retrieval_is_bounded(store, monkeypatch):
    adir, _ = store
    monkeypatch.setattr(A, "MAX_RETRIEVED_CHARS", 20)
    out = A.retrieve(adir, "hb-deadbeef", mode="full")
    assert out.startswith(LOG[:20]) and "clipped" in out


def test_the_compactor_indexes_what_it_stores(tmp_path):
    from hookbrake.compactor import compact_output

    log = "".join("tests/test_mod.py::test_%d FAILED\nE   assert %d == %d\n" % (i, i, i + 1) for i in range(400))
    adir = tmp_path / "artifacts"
    res = compact_output(log, threshold_chars=2000, artifacts_dir=adir)
    assert res.artifact_path is not None and res.handle
    st = A.stats(adir, res.handle)
    assert st["events"] > 0 and st["bytes"] > 0
