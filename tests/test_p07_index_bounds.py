"""P07: source retrieval is grounded in current source, with exact bounds, provenance and refusal.

The gate is not "the index returns something": it is that a returned slice is the current file's bytes at the stated
range, that a file which changed since indexing is not served stale, and that a path outside the root is refused.
Native reads are untouched by this module, which is asserted at the end.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from hookbrake import repoindex  # noqa: E402

SOURCE = '''"""module docstring."""


def alpha(x):
    return x + 1


def beta(y):
    return y * 2
'''


@pytest.fixture()
def repo(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text(SOURCE, encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1\n", encoding="utf-8")
    repoindex.index_repo(tmp_path, force=True)
    return tmp_path


def test_definitions_report_exact_bounds(repo):
    found = [s for s in repoindex.definitions(repo, "alpha")]
    assert found, "alpha was not indexed"
    sym = found[0]
    lines = SOURCE.splitlines()
    assert sym.line >= 1 and sym.end_line <= len(lines)
    assert lines[sym.line - 1].startswith("def alpha"), f"line {sym.line} is {lines[sym.line - 1]!r}"


def test_source_of_returns_the_current_bytes_at_the_stated_range(repo):
    sym = repoindex.definitions(repo, "beta")[0]
    got = repoindex.source_of(repo, "pkg/mod.py", sym.line, sym.end_line)
    expected = "\n".join(SOURCE.splitlines()[sym.line - 1:sym.end_line])
    assert got.rstrip("\n") == expected, f"slice mismatch: {got!r} versus {expected!r}"


def test_a_file_changed_after_indexing_is_not_served_stale(repo):
    sym = repoindex.definitions(repo, "alpha")[0]
    path = repo / "pkg" / "mod.py"
    path.write_text(SOURCE.replace("return x + 1", "return x + 999"), encoding="utf-8")
    try:
        got = repoindex.source_of(repo, "pkg/mod.py", sym.line, sym.end_line)
    except repoindex.ConcurrentModification:
        return  # refusing is the correct answer
    assert "x + 999" in got, "stale source was served after the file changed"


def test_a_path_outside_the_root_is_refused(repo):
    for bad in ("../outside.py", "/etc/passwd", "pkg/../../etc/passwd"):
        with pytest.raises(Exception):
            repoindex.source_of(repo, bad, 1, 2)


def test_sensitive_files_are_not_indexed(repo):
    names = {s.path for s in repoindex.definitions(repo, "SECRET")}
    assert not any(".env" in n for n in names), "a sensitive file reached the index"


def test_the_definition_limit_is_respected(repo):
    for i in range(30):
        (repo / "pkg" / f"m{i}.py").write_text(f"def common_{i}():\n    return {i}\n", encoding="utf-8")
    repoindex.index_repo(repo, force=True)
    assert len(repoindex.definitions(repo, "common_1", limit=5)) <= 5


def test_the_index_does_not_touch_native_reads():
    """The module is an index; it must not sit on the path of an ordinary file read."""
    import subprocess

    src = Path(repoindex.__file__).read_text(encoding='utf-8')
    assert "compact_output" not in src, "the index module reached into the compaction path"
    assert "run_wrapped_command" not in src, "the index module reached into the wrapper path"


def test_the_index_stores_posix_relative_paths_on_every_platform(repo):
    """A Windows index used to hold "pkg\\mod.py" while callers asked for "pkg/mod.py".

    The lookup missed, the re-index produced the same native row, and source_of raised FileNotFoundError for a file that
    was right there. The stored form is POSIX everywhere, so the index is portable and a caller's path matches.
    """
    import sqlite3

    repoindex.index_repo(repo)
    conn = sqlite3.connect(str(repoindex.index_path(repo)))
    try:
        paths = [r[0] for r in conn.execute("SELECT path FROM file")]
    finally:
        conn.close()
    assert paths, "the index is empty"
    assert all("\\" not in p for p in paths), paths
    assert any(p.endswith("pkg/mod.py") for p in paths), paths
    # and the round trip works from the POSIX form the caller uses
    sym = repoindex.definitions(repo, "beta")[0]
    assert repoindex.source_of(repo, "pkg/mod.py", sym.line, sym.end_line).strip()
