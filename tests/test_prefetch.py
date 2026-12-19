"""Offline validation for SO-D definition prefetch (PREDICTION-SO1).

Cases frozen in the prediction: definition found / ambiguous / none /
oversized; bound enforcement (3 defs, 2,000 chars each, 5,000 total);
append-only (original output is a strict prefix of the final result).
"""

import os
import textwrap

import pytest

from hookbrake import prefetch
from conftest import same_path, same_paths  # noqa: E402


@pytest.fixture()
def src_tree(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "core.py").write_text(textwrap.dedent('''\
        import os


        def build_index(paths):
            """Build the index."""
            idx = {}
            for p in paths:
                idx[p] = os.path.getsize(p)
            return idx


        class Indexer:
            def __init__(self, root):
                self.root = root

            def scan(self):
                return build_index([self.root])


        def helper():
            return 42
        '''))
    (pkg / "big.py").write_text(
        "def huge():\n" + "".join(f"    x{i} = {i}\n" for i in range(500)) + "    return x0\n"
    )
    (pkg / "other.py").write_text(textwrap.dedent('''\
        def unrelated():
            pass
        '''))
    return tmp_path


def test_definition_found_single(tmp_path, src_tree):
    out = "pkg/core.py:4:def build_index(paths):\n"
    block = prefetch.prefetch_block('rg -n "def build_index" pkg/', out, str(src_tree))
    assert block.startswith("\n" + prefetch.MARKER)
    assert same_path("pkg/core.py", block) and ", line 4" in block
    assert "idx[p] = os.path.getsize(p)" in block
    assert "class Indexer" not in block  # block ends at the next def-indent level


def test_append_only_prefix(tmp_path, src_tree):
    out = "pkg/core.py:4:def build_index(paths):\n"
    final = out + prefetch.prefetch_block('rg "def build_index" pkg/', out, str(src_tree))
    assert final.startswith(out)


def test_none_when_no_definition_lines(tmp_path, src_tree):
    out = "pkg/core.py:1:import os\npkg/other.py:1:def is just a comment mention\n"
    # second line's content after path:line: is not def-shaped at line start
    assert prefetch.prefetch_block('rg "os"', out, str(src_tree)) == ""


def test_none_when_not_a_search_command(tmp_path, src_tree):
    out = "pkg/core.py:4:def build_index(paths):\n"
    assert prefetch.prefetch_block("cat results.txt", out, str(src_tree)) == ""
    assert prefetch.prefetch_block("sed -n 1,5p pkg/core.py", out, str(src_tree)) == ""


def test_none_when_match_file_missing(tmp_path, src_tree):
    out = "pkg/ghost.py:4:def build_index(paths):\n"
    assert prefetch.prefetch_block('rg "def build_index"', out, str(src_tree)) == ""


def test_ambiguous_takes_first_three(tmp_path, src_tree):
    # four definition matches across the tree: capped at 3, output order kept
    out = (
        "pkg/core.py:4:def build_index(paths):\n"
        "pkg/core.py:13:class Indexer:\n"
        "pkg/core.py:21:def helper():\n"
        "pkg/other.py:1:def unrelated():\n"
    )
    block = prefetch.prefetch_block('rg "def |class " pkg/', out, str(src_tree))
    assert not same_path("pkg/other.py", block)
    assert block.count("--- pkg/") == 3


def test_oversized_block_truncated(tmp_path, src_tree):
    out = "pkg/big.py:1:def huge():\n"
    block = prefetch.prefetch_block('rg "def huge" pkg/', out, str(src_tree))
    body = block.split("--- pkg/big.py, line 1 ---\n", 1)[1]
    assert len(body.strip("\n")) <= prefetch.MAX_DEF_CHARS


def test_total_cap_never_exceeded(tmp_path, src_tree):
    out = (
        "pkg/big.py:1:def huge():\n"
        "pkg/core.py:4:def build_index(paths):\n"
        "pkg/core.py:13:class Indexer:\n"
    )
    block = prefetch.prefetch_block('rg "def |class " pkg/', out, str(src_tree))
    assert len(block) <= prefetch.MAX_TOTAL_CHARS + 2  # leading/trailing newline
    assert len(block.strip("\n")) <= prefetch.MAX_TOTAL_CHARS


def test_duplicate_match_deduped(tmp_path, src_tree):
    out = (
        "pkg/core.py:4:def build_index(paths):\n"
        "pkg/core.py:4:def build_index(paths):\n"
    )
    block = prefetch.prefetch_block('rg "def build_index" pkg/', out, str(src_tree))
    assert block.count("--- pkg/core.py") == 1


def test_no_line_number_plain_match(tmp_path, src_tree):
    out = "pkg/core.py:def build_index(paths):\n"
    block = prefetch.prefetch_block('rg "def build_index" pkg/', out, str(src_tree))
    assert prefetch.MARKER in block
    assert "idx[p] = os.path.getsize(p)" in block


def test_kill_switch(tmp_path, src_tree, monkeypatch):
    monkeypatch.setenv("HOOKBRAKE_NO_PREFETCH", "1")
    out = "pkg/core.py:4:def build_index(paths):\n"
    assert prefetch.prefetch_block('rg "def build_index" pkg/', out, str(src_tree)) == ""


def test_git_grep_qualifies(tmp_path, src_tree):
    out = "pkg/core.py:4:def build_index(paths):\n"
    block = prefetch.prefetch_block('git grep -n "def build_index"', out, str(src_tree))
    assert prefetch.MARKER in block


# --- v3f: compound shell lines qualify through any search segment ---


def test_compound_semicolon_search_segment_fires(tmp_path, src_tree):
    cmd = "git status --short; rg -n 'def build_index' pkg/; head -5 CHANGES.rst"
    out = " M pkg/core.py\npkg/core.py:4:def build_index(paths):\n"
    block = prefetch.prefetch_block(cmd, out, str(src_tree))
    assert prefetch.MARKER in block
    assert same_path("pkg/core.py", block) and ", line 4" in block


def test_compound_newline_script_fires(tmp_path, src_tree):
    cmd = "git status --short\nrg --files --hidden\nrg -n 'def build_index' pkg/\nhead -5 CHANGES.rst"
    out = "pkg/core.py:4:def build_index(paths):\n"
    block = prefetch.prefetch_block(cmd, out, str(src_tree))
    assert prefetch.MARKER in block


def test_compound_and_chain_fires(tmp_path, src_tree):
    cmd = "cd pkg && rg -n 'def build_index' ."
    out = "core.py:4:def build_index(paths):\n"
    block = prefetch.prefetch_block(cmd, out, str(tmp_path / "pkg"))
    assert prefetch.MARKER in block


def test_compound_without_search_stays_silent(tmp_path, src_tree):
    cmd = "git status --short; sed -n '1,5p' pkg/core.py; git diff --stat"
    out = "pkg/core.py:4:def build_index(paths):\n"
    assert prefetch.prefetch_block(cmd, out, str(src_tree)) == ""


def test_quoted_pipe_in_pattern_does_not_break_trigger(tmp_path, src_tree):
    # the literal | inside the quoted rg pattern is not a segment separator
    cmd = "git status; rg -n 'class (Indexer|Other)|def build_index' pkg/"
    out = "pkg/core.py:13:class Indexer:\npkg/core.py:4:def build_index(paths):\n"
    block = prefetch.prefetch_block(cmd, out, str(src_tree))
    assert prefetch.MARKER in block
    assert same_path("pkg/core.py", block) and ", line 13" in block


def test_compound_still_append_only(tmp_path, src_tree):
    cmd = "git status --short; rg -n 'def build_index' pkg/"
    out = "pkg/core.py:4:def build_index(paths):\n"
    final = out + prefetch.prefetch_block(cmd, out, str(src_tree))
    assert final.startswith(out)
