"""D1, second half: `--full` is bounded, and `--out` does not hold the file in memory.

The triage in `docs/audit/unresolved-risk-triage.md` left D1 as a real defect: `read_window` was bounded, but
`hookbrake retrieve --full` read the whole stored file into memory and `--out` wrote it whole, on a path a model
can call. A recovery route that can pull an arbitrarily large log through a tool call is the cost the compaction
existed to avoid.

What changed: `--full` is bounded by `retrieval.MAX_FULL_CHARS` and refuses with a pointer to `--offset`/`--limit`;
`--out` streams the stored bytes in chunks, so an export has no size ceiling and no whole-file string.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from hookbrake.owneronly import is_owner_only

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import cli, retrieval  # noqa: E402

SMALL = "".join(f"line {i:05d}\n" for i in range(200))          # ~2 KB
BIG = "x" * (retrieval.MAX_FULL_CHARS + 50_000)                  # over the bound, ~1 MB


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_HOME", str(tmp_path))
    art = tmp_path / "artifacts"
    art.mkdir()
    (art / "abcdef012345.log").write_text(SMALL, encoding="utf-8")
    (art / "ffffffffffff.log").write_text(BIG, encoding="utf-8")
    return tmp_path


def _run(argv, capsys):
    code = cli.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


def test_a_full_read_under_the_bound_still_prints_everything(home, capsys):
    code, out, err = _run(["retrieve", "hb-abcdef012345", "--full"], capsys)

    assert code == 0
    assert out == SMALL
    assert err == ""


def test_a_full_read_over_the_bound_is_refused_and_names_the_bounded_route(home, capsys):
    code, out, err = _run(["retrieve", "hb-ffffffffffff", "--full"], capsys)

    assert code == 2
    assert out == "", "a refused full read printed the thing it refused to read"
    assert "--offset" in err and "--limit" in err, err


def test_the_window_still_pages_the_large_artifact(home, capsys):
    """The refusal has to leave a way to read the file, or it is a regression dressed as a bound."""
    code, out, err = _run(["retrieve", "hb-ffffffffffff", "--limit", "1000"], capsys)

    assert code == 0
    assert len(out) == 1000
    assert "next" in err.lower() or "offset" in err.lower()


def test_out_writes_the_whole_large_artifact_without_the_full_read_bound(home, tmp_path, capsys):
    target = tmp_path / "export.log"

    code, out, err = _run(["retrieve", "hb-ffffffffffff", "--out", str(target)], capsys)

    assert code == 0, err
    assert target.read_text(encoding="utf-8") == BIG, "the export is not the stored bytes"
    # Owner-only through the same check the config file and the session record are judged by: the mode bits on
    # POSIX, the DACL on Windows, where a mode comparison reads 0o666 on every writable file and proves nothing.
    assert is_owner_only(target)


def test_read_full_raises_rather_than_returning_a_truncated_string(home):
    with pytest.raises(retrieval.HandleError) as exc:
        retrieval.read_full("hb-ffffffffffff", [home / "artifacts"])

    assert "offset" in str(exc.value)


def test_the_bound_is_a_constant_that_can_be_read_and_lowered(home):
    """A caller with less memory can ask for less; the default is a constant, not a magic number in the CLI."""
    with pytest.raises(retrieval.HandleError):
        retrieval.read_full("hb-abcdef012345", [home / "artifacts"], max_chars=10)
    assert retrieval.read_full("hb-abcdef012345", [home / "artifacts"]).startswith("line 00000")
