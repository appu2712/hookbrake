"""P07.5: the query surface's own tests, and the freshness claims it must not make.

The pattern in most of these rows is the same: the answer has to be grounded in bytes that were read now, bounded when
it is broad, and explicit when it does not know.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hookbrake import graph as g  # noqa: E402
from hookbrake import repotools as rt  # noqa: E402
from conftest import same_path, same_paths  # noqa: E402


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    home = tmp_path / "hbhome"
    home.mkdir()
    monkeypatch.setenv("HOOKBRAKE_HOME", str(home))
    root = tmp_path / "proj"
    (root / "pkg").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "core.py").write_text(
        "def alpha(x):\n"
        "    return x + 1\n"
        "\n"
        "class Thing:\n"
        "    def beta(self):\n"
        "        return 'b'\n",
        encoding="utf-8")
    (root / "pkg" / "other.py").write_text("def alpha(y):\n    return y\n", encoding="utf-8")
    (root / "tests" / "test_core.py").write_text(
        "from pkg.core import alpha\n\n\ndef test_alpha():\n    assert alpha(1) == 2\n", encoding="utf-8")
    (root / "notes.txt").write_text("alpha appears here too\n", encoding="utf-8")
    return root


def test_symbol_search_reports_ambiguity_instead_of_choosing(repo):
    result = rt.symbol_search(repo, "alpha")
    # `alpha` also appears inside `test_alpha`, so the match is a substring match and the result says it is ambiguous
    # rather than picking the one the caller probably meant.
    assert result.matched >= 2 and result.returned == result.matched
    assert result.ambiguous is True
    assert result.bytes_emitted > 0 and result.elapsed_ms >= 0


def test_symbol_search_is_bounded_and_offers_a_cursor(repo):
    first = rt.symbol_search(repo, "alpha", limit=1)
    assert first.returned == 1 and first.truncated and first.cursor == 1
    second = rt.symbol_search(repo, "alpha", limit=1, cursor=first.cursor)
    assert second.returned == 1 and second.items[0].path != first.items[0].path


def test_a_symbol_read_is_byte_exact_against_a_native_read(repo):
    sym = rt.symbol_search(repo, "Thing", kind="class").items[0]
    result = rt.read_symbol(repo, sym.path, sym.line, sym.end_line)
    # Built from the file's own bytes with their own line endings: joining with "\n" made this a test of the fixture's
    # newlines rather than of the product's read, and it failed on Windows where the fixture is CRLF.
    raw = (repo / sym.path).read_bytes().splitlines(keepends=True)
    native = b"".join(raw[sym.line - 1:sym.end_line]).decode("utf-8")
    assert result.items[0] == native
    assert result.provenance[0].freshness == rt.VERIFIED_NOW
    assert len(result.provenance[0].content_hash) == 64


def test_a_read_against_the_wrong_hash_is_refused_not_served(repo):
    result = rt.read_symbol(repo, "pkg/core.py", 1, 2, expected_hash="0" * 64)
    assert result.empty and result.certainty == "stale"
    assert "hash" in result.note


def test_a_hash_change_without_an_mtime_change_is_still_detected(repo, monkeypatch):
    target = repo / "pkg" / "core.py"
    before = rt.read_symbol(repo, "pkg/core.py", 1, 1)
    stat = target.stat()
    target.write_text("def gamma(x):\n    return x + 1\n\nclass Thing:\n    def beta(self):\n        return 'b'\n",
                      encoding="utf-8")
    os.utime(target, (stat.st_atime, stat.st_mtime))
    after = rt.read_symbol(repo, "pkg/core.py", 1, 1)
    assert after.provenance[0].content_hash != before.provenance[0].content_hash
    assert "gamma" in after.items[0]


def test_path_traversal_and_symlinks_out_of_the_root_are_refused(repo, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("SECRET = 1\n", encoding="utf-8")
    assert rt.read_symbol(repo, "../outside.py", 1, 1).empty
    link = repo / "link.py"
    link.symlink_to(outside)
    assert rt.read_symbol(repo, "link.py", 1, 1).empty
    assert rt.find_text(repo, "SECRET").matched == 0


def test_a_sensitive_file_is_not_searched_or_read(repo):
    (repo / ".env").write_text("API_KEY=supersecret\n", encoding="utf-8")
    assert rt.read_symbol(repo, ".env", 1, 1).empty
    assert rt.find_text(repo, "supersecret").matched == 0


def test_crlf_and_unicode_are_returned_exactly(repo):
    (repo / "pkg" / "uni.py").write_bytes("def café():\r\n    return 'héllo'\r\n".encode("utf-8"))
    result = rt.read_symbol(repo, "pkg/uni.py", 1, 2)
    assert result.items[0] == "def café():\r\n    return 'héllo'\r\n"


def test_a_deleted_file_is_missing_not_empty(repo):
    (repo / "pkg" / "gone.py").write_text("x = 1\n", encoding="utf-8")
    rt.symbol_search(repo, "x")
    (repo / "pkg" / "gone.py").unlink()
    result = rt.read_symbol(repo, "pkg/gone.py", 1, 1)
    assert result.empty and result.certainty == rt.MISSING


def test_find_text_reports_matched_versus_returned(repo):
    result = rt.find_text(repo, "alpha", limit=1)
    assert result.matched >= 3 and result.returned == 1 and result.truncated
    assert result.bytes_read > 0 and result.cursor == 1


def test_find_text_refuses_an_oversized_pattern(repo):
    result = rt.find_text(repo, "a" * (rt.MAX_PATTERN + 1))
    assert result.empty and "refused" in result.note


def test_references_separate_parsed_from_text_matches(repo):
    result = rt.references(repo, "core")
    kinds = {kind for _item, kind in result.items}
    assert rt.DEFINITE in kinds
    assert "definite = a parsed import" in result.note


def test_relevant_tests_is_advisory_and_says_so(repo):
    result = rt.relevant_tests(repo, "pkg/core.py")
    assert result.items and "advisory" in result.note


def test_change_summary_is_by_content_hash_and_refuses_a_revision_claim(repo):
    rt.symbol_search(repo, "alpha")
    (repo / "pkg" / "other.py").write_text("def alpha(y):\n    return y + 1\n", encoding="utf-8")
    changed = rt.change_summary(repo)
    assert same_paths("pkg/other.py", changed.items)
    claimed = rt.change_summary(repo, base_revision="abc123")
    assert "not supported" in claimed.note


def test_locate_error_asks_the_selection_query_and_reads_the_source(repo):
    graph = g.Graph(artifacts=1)
    graph.nodes["event:tests/test_core.py::test_alpha@tests/test_core.py"] = g.Node(
        "event:tests/test_core.py::test_alpha@tests/test_core.py", "event", "tests/test_core.py::test_alpha")
    graph.nodes["file:tests/test_core.py"] = g.Node("file:tests/test_core.py", "file", "tests/test_core.py")
    graph.nodes["artifact:hb-aaaa1111"] = g.Node("artifact:hb-aaaa1111", "artifact", "hb-aaaa1111")
    graph.edges.append(g.Edge("artifact:hb-aaaa1111", "event:tests/test_core.py::test_alpha@tests/test_core.py",
                              "contains"))
    graph.edges.append(g.Edge("event:tests/test_core.py::test_alpha@tests/test_core.py", "file:tests/test_core.py",
                              "at"))
    result = rt.locate_error(repo, graph, "test_alpha")
    assert result.items and same_path("tests/test_core.py", str(result.items[0][0]))
    assert "test_alpha" in result.items[0][1]
    assert result.provenance[0].freshness == rt.VERIFIED_NOW


def test_locate_error_with_no_graph_evidence_stays_unknown(repo):
    result = rt.locate_error(repo, g.Graph(), "test_unknown")
    assert result.empty and result.certainty == "unknown"
    assert "not a source index" in result.note or "knows no file" in result.note


def test_the_cli_surface_answers_the_same_questions(repo, capsys, monkeypatch):
    """07.3 asks for an explicit tool surface; the CLI is it, and it must go through the same query code."""
    from hookbrake import cli

    monkeypatch.chdir(repo)
    assert cli.main(["repo", "--symbol", "alpha", "--json"]) == 0
    out = capsys.readouterr().out
    assert '"query": "repo.symbol_search"' in out and '"matched"' in out
    assert cli.main(["repo", "--read", "pkg/core.py", "--start", "1", "--end", "2"]) == 0
    assert "def alpha(x):" in capsys.readouterr().out
    assert cli.main(["repo", "--find", "return", "--limit", "1"]) == 0
    assert "repo.find_text" in capsys.readouterr().out
    assert cli.main(["repo"]) == 2  # no operation named: a usage error, not a guess


# -- the encoding defect: never substitute a character and call it exact source ------------------------------------
def test_latin1_source_is_read_faithfully_and_the_encoding_is_reported(repo):
    """Latin-1 cannot fail to decode, and every byte maps to a code point, so the text is the bytes - and it says so."""
    (repo / "pkg" / "latin.py").write_bytes(b"def caf\xe9():\n    return 1\n")
    result = rt.read_symbol(repo, "pkg/latin.py", 1, 2)
    assert result.items[0] == "def café():\n    return 1\n"
    assert result.provenance[0].encoding == "latin-1"


def test_a_utf16_bom_file_is_decoded_exactly(repo):
    (repo / "pkg" / "wide.py").write_bytes("def wíde():\n    return 2\n".encode("utf-16"))
    result = rt.read_symbol(repo, "pkg/wide.py", 1, 2)
    assert result.items[0] == "def wíde():\n    return 2\n"
    assert result.provenance[0].encoding == "utf-16"


def test_undecodable_bytes_are_refused_rather_than_replaced(repo):
    """The defect: a replacement character returned as if it were the source. The answer is a refusal with a reason."""
    (repo / "pkg" / "bad.py").write_bytes(b"def broken():\n    return '\xff\xfe\x00bad'\n")
    result = rt.read_symbol(repo, "pkg/bad.py", 1, 2)
    # either it decodes faithfully in some encoding, or it is refused - never returned with U+FFFD standing in
    if result.items:
        assert "\ufffd" not in result.items[0]
    else:
        assert result.certainty in (rt.UNDECODABLE, rt.MISSING)
        assert "exact text" in result.note or "not readable" in result.note


def test_find_text_does_not_search_a_file_it_cannot_decode_exactly(repo):
    (repo / "pkg" / "weird.py").write_bytes(b"needle \xff\xfe\x00 needle\n")
    result = rt.find_text(repo, "needle")
    for rel, _lineno, _line in result.items:
        assert "\ufffd" not in _line, f"{rel} was searched with substituted characters"


def test_the_provenance_does_not_claim_to_have_detected_the_encoding(repo):
    """Byte-faithful is not detection: a Latin-1 fallback must not read as 'this is what the author wrote in'."""
    (repo / "pkg" / "latin.py").write_bytes(b"x = '\xe9'\n")
    prov = rt.read_symbol(repo, "pkg/latin.py", 1, 1).provenance[0]
    assert prov.encoding == "latin-1"
    assert prov.decoding == "byte-faithful, not detected"
    assert "not detected" in prov.render()
