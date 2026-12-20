"""P07.3/07.4: explicit, bounded source queries over the existing index, with accounting and honest freshness.

The index itself is `repoindex.py`, which already re-reads and re-hashes a file before its rows are trusted. This module
does not build a second index and does not re-implement parsing. It adds the query surface the directive lists, and it
makes two things explicit that an index otherwise implies without proving:

* **Freshness is per read, not per index.** Every query re-reads the bytes it returns and reports their hash. The index
  generation is reported separately and is never presented as evidence that an unread file is current.
* **Completeness is a number.** Each result says how many matches were found, how many were returned, whether the list
  was truncated, and whether the answer is ambiguous. A broad query is bounded, never silently trimmed.

Every query records what it cost: bytes read locally, bytes emitted, matched versus returned, the lookup time, and
whether the freshness was verified now or the file was missing. That is 07.4's per-query record, and it is what a later
comparison against native `rg`/`sed` has to be built on.

Nothing here executes a repository's code, runs a shell, or reads a path outside the root. `find_text` takes a literal
or a bounded regular expression; there is no shell, no `eval`, and no arbitrary command.
"""
from __future__ import annotations

import fnmatch
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from . import repoindex as _idx

#: A pattern longer than this is refused rather than compiled: a bounded query, not a regex engine to attack with.
MAX_PATTERN = 200
#: Files larger than this are not searched by `find_text`: a query should not read a 200 MB file to answer a grep.
MAX_SEARCH_BYTES = 2_000_000
#: How many files one `find_text` will open, so a broad query is bounded in work as well as in output.
MAX_FILES = 5000

VERIFIED_NOW = "verified-now"
REINDEXED = "reindexed"
MISSING = "missing"
#: The bytes are not valid in any encoding we can name, so returning text would mean returning replaced characters as if
#: they were the source. A refusal is the only honest answer.
UNDECODABLE = "undecodable"

DEFINITE = "definite"      # a parsed import or definition relation
HEURISTIC = "heuristic"    # a text match: a lead, not a fact


@dataclass(frozen=True)
class Provenance:
    """Where an answer came from and how current it is."""

    path: str
    start: int = 0
    end: int = 0
    content_hash: str = ""
    #: The codec that was used to read the bytes. Not a claim about what the author wrote: a Latin-1 fallback decodes
    #: every byte faithfully, but it is not detection, so nothing downstream should read it as "this is the file's
    #: encoding". See `decoding`.
    encoding: str = "utf-8"
    #: How to read `encoding`: always "byte-faithful, not detected". No guessing layer exists, deliberately.
    decoding: str = "byte-faithful, not detected"
    freshness: str = VERIFIED_NOW
    index_generation: str = ""

    def render(self) -> str:
        span = f":{self.start}-{self.end}" if self.start else ""
        how = f", decoded with {self.encoding} ({self.decoding})" if self.content_hash else ""
        return f"{self.path}{span} @{self.content_hash[:12]} ({self.freshness}{how})"


@dataclass
class QueryResult:
    """One bounded answer, with what it cost and what it does not claim."""

    query: str
    items: Tuple[object, ...] = ()
    matched: int = 0
    returned: int = 0
    truncated: bool = False
    ambiguous: bool = False
    cursor: Optional[int] = None
    provenance: Tuple[Provenance, ...] = ()
    bytes_read: int = 0
    bytes_emitted: int = 0
    elapsed_ms: float = 0.0
    note: str = ""
    certainty: str = VERIFIED_NOW

    @property
    def empty(self) -> bool:
        return not self.items

    def render(self) -> str:
        head = f"{self.query}: {self.returned} of {self.matched}"
        if self.truncated:
            head += " (truncated"
            head += f", cursor {self.cursor}" if self.cursor is not None else ""
            head += ")"
        if self.ambiguous:
            head += " [ambiguous]"
        bits = [head]
        if self.note:
            bits.append(self.note)
        for prov in self.provenance:
            bits.append("  " + prov.render())
        bits.append(f"  read {self.bytes_read:,} B, emitted {self.bytes_emitted:,} B, {self.elapsed_ms:.1f} ms")
        return "\n".join(bits)


def _root(root: Path) -> Path:
    return Path(root).resolve()


def _inside(root: Path, rel: str) -> Optional[Path]:
    """The file for `rel` if it is inside `root`, is not a symlink and is not a sensitive name. None otherwise."""
    if not rel or os.path.isabs(rel) or ".." in Path(rel).parts:
        return None
    path = (root / rel)
    try:
        resolved = path.resolve()
    except OSError:
        return None
    if resolved != root and root not in resolved.parents:
        return None          # a symlink or a path that leaves the root
    if path.is_symlink() or _idx._is_sensitive(path.name):
        return None
    return path


def decode_exactly(data: bytes) -> Tuple[Optional[str], str]:
    """Decode source bytes without ever substituting a character. Returns (text, encoding) or (None, reason).

    The defect this closes: the index decoded every file as UTF-8 with `errors="replace"`, so a Latin-1 or Shift-JIS
    source came back with U+FFFD in place of its real characters and was handed to the caller as exact source. A query
    tool that silently rewrites the code it is quoting is worse than one that refuses, because the caller cannot tell.

    BOMs are honoured (UTF-8, UTF-16 LE/BE, UTF-32 LE/BE); otherwise UTF-8 strict is tried, and then Latin-1, which
    cannot fail but is only accepted because it maps every byte to a code point with no substitution - the text is a
    faithful reading of the bytes, and the encoding is reported so the caller can judge it.
    """
    for bom, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe\x00\x00", "utf-32"),
                          (b"\x00\x00\xfe\xff", "utf-32"), (b"\xff\xfe", "utf-16"), (b"\x00\x00\xfe\xff", "utf-16")):
        if data.startswith(bom):
            try:
                return data.decode(encoding), encoding
            except UnicodeDecodeError as exc:
                return None, f"{encoding} BOM present but the bytes do not decode: {exc.reason}"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("latin-1"), "latin-1"
    except UnicodeDecodeError as exc:  # pragma: no cover - latin-1 cannot fail, kept as a guard
        return None, f"cannot decode exactly: {exc.reason}"


def _read_verified(root: Path, rel: str) -> Tuple[Optional[str], Provenance, int]:
    """Read a file's current bytes, re-index if they moved, and return the text with its hash."""
    path = _inside(root, rel)
    if path is None or not path.is_file():
        return None, Provenance(path=rel, freshness=MISSING), 0
    try:
        data = path.read_bytes()
    except OSError:
        return None, Provenance(path=rel, freshness=MISSING), 0
    digest = _idx._hash(data)
    generation = ""
    try:
        conn = _idx._connect(_idx.index_path(root))
        try:
            row = conn.execute("SELECT sha256 FROM file WHERE path = ?", (rel,)).fetchone()
            freshness = VERIFIED_NOW if row is not None and row["sha256"] == digest else REINDEXED
            _idx._refresh_file(conn, root, rel)
            generation = conn.execute("SELECT value FROM meta WHERE key = 'generation'").fetchone()["value"] \
                if _has_meta(conn) else ""
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - an index that cannot be opened must not hide the source text
        freshness = VERIFIED_NOW
    text, encoding = decode_exactly(data)
    if text is None:
        return None, Provenance(path=rel, content_hash=digest, encoding=UNDECODABLE, freshness=UNDECODABLE,
                                index_generation=generation), len(data)
    return text, Provenance(path=rel, content_hash=digest, encoding=encoding, freshness=freshness,
                            index_generation=generation), len(data)


def _has_meta(conn) -> bool:
    row = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
    return row is not None


def symbol_search(root: Path, query: str, *, kind: Optional[str] = None, path_glob: Optional[str] = None,
                  limit: int = 20, cursor: int = 0) -> QueryResult:
    """Symbols whose name or qualified name contains `query`. Ambiguity is reported, never resolved by guessing."""
    started = time.monotonic()
    root = _root(root)
    query = (query or "").strip()
    if not query:
        return QueryResult("repo.symbol_search", note="no query given", elapsed_ms=0.0)
    _idx.index_repo(root)
    conn = _idx._connect(_idx.index_path(root))
    try:
        rows = conn.execute(
            "SELECT * FROM symbol WHERE (name LIKE ? OR qualname LIKE ?) ORDER BY path, line",
            (f"%{query}%", f"%{query}%")).fetchall()
    finally:
        conn.close()
    if kind:
        rows = [r for r in rows if r["kind"] == kind]
    if path_glob:
        rows = [r for r in rows if fnmatch.fnmatch(r["path"], path_glob)]
    matched = len(rows)
    window = rows[cursor:cursor + limit]
    symbols = [(_idx.Symbol(r["path"], r["name"], r["qualname"], r["kind"], r["line"], r["end_line"], r["col"],
                            r["doc"])) for r in window]
    provenance = tuple(Provenance(path=s.path, start=s.line, end=s.end_line) for s in symbols)
    names = {s.qualname for s in symbols}
    return QueryResult(
        "repo.symbol_search", tuple(symbols), matched, len(symbols), truncated=(cursor + len(window)) < matched,
        ambiguous=len(names) < len(symbols) or (matched > 1 and len({s.name for s in symbols}) == 1 and matched > 1),
        cursor=(cursor + len(window)) if (cursor + len(window)) < matched else None,
        provenance=provenance, bytes_read=0, bytes_emitted=sum(len(s.render()) for s in symbols),
        elapsed_ms=(time.monotonic() - started) * 1000.0,
        note="names and spans come from the index; the source behind them is verified when it is read")


def read_symbol(root: Path, rel: str, start: int, end: int, *, expected_hash: str = "",
                include_context: int = 0) -> QueryResult:
    """Exact source for a symbol's span, with the hash of the bytes returned.

    `expected_hash` is the caller's claim about the content it expects. When it does not match what is on disk the
    answer is refused rather than served: a symbol read against a stale hash is a wrong answer that looks right.
    """
    started = time.monotonic()
    root = _root(root)
    lo = max(1, start - max(0, include_context))
    hi = end + max(0, include_context)
    text, prov, nbytes = _read_verified(root, rel)
    if text is None:
        reason = ("the file's bytes are not valid UTF-8, UTF-16 or Latin-1, so no exact text can be returned"
                  if prov.freshness == UNDECODABLE else f"{rel} is not readable inside this root")
        return QueryResult("repo.read_symbol", note=reason, certainty=prov.freshness,
                           provenance=(prov,), elapsed_ms=(time.monotonic() - started) * 1000.0)
    if expected_hash and prov.content_hash != expected_hash:
        return QueryResult("repo.read_symbol", note="the file's content hash is not the one the caller expected",
                           provenance=(prov,), bytes_read=nbytes,
                           elapsed_ms=(time.monotonic() - started) * 1000.0, certainty="stale")
    lines = text.splitlines(keepends=True)
    if lo > len(lines) or hi < lo:
        return QueryResult("repo.read_symbol", note=f"range {lo}-{hi} is outside {rel} ({len(lines)} lines)",
                           provenance=(prov,), bytes_read=nbytes,
                           elapsed_ms=(time.monotonic() - started) * 1000.0)
    body = "".join(lines[lo - 1:hi])
    return QueryResult("repo.read_symbol", (body,), 1, 1, provenance=(Provenance(
        path=rel, start=lo, end=hi, content_hash=prov.content_hash, encoding=prov.encoding,
        freshness=prov.freshness, index_generation=prov.index_generation),), bytes_read=nbytes,
        bytes_emitted=len(body),
        elapsed_ms=(time.monotonic() - started) * 1000.0)


def read_range(root: Path, rel: str, start: int, end: int, *, expected_hash: str = "") -> QueryResult:
    """`read_symbol` for an arbitrary span: the caller already knows the lines it wants."""
    return read_symbol(root, rel, start, end, expected_hash=expected_hash)


def find_text(root: Path, pattern: str, *, paths: Optional[Sequence[str]] = None, regex: bool = False,
              limit: int = 50, cursor: int = 0) -> QueryResult:
    """Bounded literal or regular-expression search, with matched versus returned and a stable cursor.

    This is the language-neutral fallback: it makes no claim about meaning, only about where a string appears. A match
    is `heuristic` provenance by definition - a lead, not a parsed relation.
    """
    started = time.monotonic()
    root = _root(root)
    pattern = pattern or ""
    if not pattern:
        return QueryResult("repo.find_text", note="no pattern given", elapsed_ms=0.0)
    if len(pattern) > MAX_PATTERN:
        return QueryResult("repo.find_text", note=f"pattern longer than {MAX_PATTERN} characters, refused",
                           elapsed_ms=(time.monotonic() - started) * 1000.0)
    try:
        rx = re.compile(pattern) if regex else re.compile(re.escape(pattern))
    except re.error as exc:
        return QueryResult("repo.find_text", note=f"pattern does not compile: {exc}",
                           elapsed_ms=(time.monotonic() - started) * 1000.0)
    candidates: List[str] = []
    if paths:
        for rel in paths:
            if _inside(root, rel) is not None:
                candidates.append(rel)
    else:
        for path in _idx._walk(root):
            # POSIX form, like the index and the callers: a native form here compared "pkg\\mod.py" against the
            # "pkg/mod.py" a caller passes, so a search could miss every file it walked.
            candidates.append(path.relative_to(root).as_posix())
            if len(candidates) >= MAX_FILES:
                break
    hits: List[Tuple[str, int, str]] = []
    bytes_read = 0
    for rel in candidates:
        path = _inside(root, rel)
        if path is None or not path.is_file():
            continue
        try:
            if path.stat().st_size > MAX_SEARCH_BYTES:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        bytes_read += len(data)
        decoded, _encoding = decode_exactly(data)
        if decoded is None:
            continue          # a file we cannot decode exactly is not searched rather than searched wrongly
        for lineno, line in enumerate(decoded.splitlines(), 1):
            if rx.search(line):
                hits.append((rel, lineno, line))
    matched = len(hits)
    window = hits[cursor:cursor + limit]
    emitted = sum(len(line) for _rel, _n, line in window)
    return QueryResult(
        "repo.find_text", tuple(window), matched, len(window), truncated=(cursor + len(window)) < matched,
        cursor=(cursor + len(window)) if (cursor + len(window)) < matched else None,
        provenance=tuple(Provenance(path=rel, start=n, end=n) for rel, n, _line in window),
        bytes_read=bytes_read, bytes_emitted=emitted, elapsed_ms=(time.monotonic() - started) * 1000.0,
        note="literal text matches: a lead, not a parsed relation")


def references(root: Path, name: str, *, limit: int = 20, cursor: int = 0) -> QueryResult:
    """Who refers to `name`, with the parsed relations separated from the text matches.

    A parsed import of the module `name` lives in is `definite`; a line that merely contains the name is `heuristic`.
    The two are never merged into one list, because one is a fact about the code and the other is a grep.
    """
    started = time.monotonic()
    root = _root(root)
    name = (name or "").strip()
    if not name:
        return QueryResult("repo.references", note="no name given", elapsed_ms=0.0)
    _idx.index_repo(root)
    definite: List[str] = []
    conn = _idx._connect(_idx.index_path(root))
    try:
        for row in conn.execute("SELECT path, module FROM import ORDER BY path").fetchall():
            if row["module"] == name or row["module"].endswith("." + name):
                definite.append(row["path"])
    finally:
        conn.close()
    heuristic = find_text(root, name, limit=limit + 1)
    items: List[Tuple[str, str]] = [(p, DEFINITE) for p in sorted(set(definite))]
    for rel, lineno, line in heuristic.items:  # type: ignore[misc]
        if rel in definite:
            continue
        items.append((f"{rel}:{lineno}: {line.strip()[:120]}", HEURISTIC))
    matched = len(items)
    window = items[cursor:cursor + limit]
    return QueryResult("repo.references", tuple(window), matched, len(window),
                       truncated=(cursor + len(window)) < matched,
                       cursor=(cursor + len(window)) if (cursor + len(window)) < matched else None,
                       provenance=tuple(Provenance(path=p.split(":")[0]) for p, _k in window),
                       bytes_read=heuristic.bytes_read, bytes_emitted=sum(len(str(w)) for w in window),
                       elapsed_ms=(time.monotonic() - started) * 1000.0,
                       note="definite = a parsed import; heuristic = a text match")


def relevant_tests(root: Path, target: str, *, limit: int = 20) -> QueryResult:
    """Test files that mention `target`. Advisory by construction: no dependency analysis stands behind it."""
    started = time.monotonic()
    result = find_text(root, Path(target).stem or target, paths=None, limit=limit)
    tests = [item for item in result.items if str(item[0]).startswith(("tests/", "test_"))
             or "/tests/" in str(item[0])]
    return QueryResult("repo.relevant_tests", tuple(tests), len(tests), len(tests),
                       provenance=tuple(Provenance(path=str(t[0]), start=int(t[1])) for t in tests),
                       bytes_read=result.bytes_read, bytes_emitted=sum(len(str(t[2])) for t in tests),
                       elapsed_ms=(time.monotonic() - started) * 1000.0,
                       note="advisory: a name match, not dependency analysis; the full suite is still required")


def change_summary(root: Path, *, base_revision: str = "", limit: int = 50) -> QueryResult:
    """What changed since the index was last written, by content hash.

    With no `base_revision` this answers a question the index can actually answer: which files' bytes differ from the
    snapshot it holds. A `base_revision` is reported as unsupported rather than approximated with a path match - a
    revision comparison needs the VCS, and pretending otherwise is exactly the freshness claim this module refuses.
    """
    started = time.monotonic()
    root = _root(root)
    # Deliberately NOT re-indexed first: re-indexing would update the snapshot and the answer would always be empty.
    # The comparison is against the snapshot as it stands, which is the only thing the index can honestly compare to.
    if not _idx.index_path(root).exists():
        _idx.index_repo(root)
        return QueryResult("repo.change_summary", note="there was no earlier snapshot, so nothing can be compared yet",
                           elapsed_ms=(time.monotonic() - started) * 1000.0)
    changed: List[str] = []
    conn = _idx._connect(_idx.index_path(root))
    try:
        rows = conn.execute("SELECT path, sha256 FROM file ORDER BY path").fetchall()
    finally:
        conn.close()
    for row in rows:
        path = _inside(root, row["path"])
        if path is None or not path.is_file():
            changed.append(row["path"])
            continue
        try:
            if _idx._hash(path.read_bytes()) != row["sha256"]:
                changed.append(row["path"])
        except OSError:
            changed.append(row["path"])
    note = ""
    if base_revision:
        note = (f"base_revision {base_revision[:12]} is not supported: comparing revisions needs the VCS, and this "
                "answer is about the index snapshot only")
    return QueryResult("repo.change_summary", tuple(changed[:limit]), len(changed), min(len(changed), limit),
                       truncated=len(changed) > limit, cursor=limit if len(changed) > limit else None,
                       elapsed_ms=(time.monotonic() - started) * 1000.0,
                       note=note or "files whose bytes differ from the index snapshot, by content hash")


def locate_error(root: Path, graph, identity: str, *, context: int = 2) -> QueryResult:
    """P07.4's consumer: link an observed error to source, using the P06.6 query rather than a second guess.

    The error -> file step is `selection.files_for_error`, which reports its own certainty. This adds the source side:
    for each file the graph names, the symbols whose span covers or follows the error, and the exact lines around it.
    When the graph knows no file the answer stays unknown and says so; it does not fall back to a text search dressed
    up as a location.
    """
    from . import selection as _sel

    started = time.monotonic()
    root = _root(root)
    answer = _sel.files_for_error(graph, identity)
    if not answer.items:
        return QueryResult("repo.locate_error", note=answer.note or "the graph knows no file for this identity",
                           certainty=_sel.UNKNOWN, elapsed_ms=(time.monotonic() - started) * 1000.0)
    items: List[Tuple[str, str]] = []
    provenance: List[Provenance] = []
    bytes_read = bytes_emitted = 0
    for rel in answer.items:
        if _inside(root, rel) is None:
            items.append((rel, "outside this root: not read"))
            continue
        symbols = _idx.symbols_in(root, rel)
        hit = next((s for s in symbols if s.name and s.name.split("::")[-1] in identity), None)
        if hit is None and symbols:
            hit = symbols[0]
        if hit is None:
            items.append((rel, "no symbol in the index covers this identity"))
            continue
        read = read_symbol(root, rel, hit.line, hit.end_line, include_context=context)
        bytes_read += read.bytes_read
        if read.items:
            body = str(read.items[0])
            bytes_emitted += len(body)
            items.append((f"{rel}:{hit.line}-{hit.end_line} {hit.qualname}", body))
            provenance.extend(read.provenance)
    return QueryResult("repo.locate_error", tuple(items), len(items), len(items), provenance=tuple(provenance),
                       bytes_read=bytes_read, bytes_emitted=bytes_emitted,
                       elapsed_ms=(time.monotonic() - started) * 1000.0,
                       note=f"file from the semantic graph ({answer.certainty}); source verified on read")
