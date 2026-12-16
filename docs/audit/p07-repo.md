# P07: targeted source retrieval over the existing index

Read from the directive's own P07 section (line 650 onward), not from memory of it. Two instructions carried in from the
supervisor shape the whole round: P07 has to end with something that actually asks the P06.6 queries, and the index must
not imply a freshness it cannot prove.

## 07.1: what the existing index already guarantees

`repoindex.py` is not rebuilt and not duplicated. Its inventory, as audited this round:

| Property | What it does |
| --- | --- |
| Freshness | every retrieval re-reads the file's bytes and re-hashes them; a mismatch re-indexes the whole tree and re-checks, and if the row still disagrees the read returns nothing. `source_of` and `definitions` both go through it. |
| Identity | index path and repo identity are digests of the resolved root, in `HOOKBRAKE_HOME`, never inside the tree |
| Privacy | the index is `chmod 0600` (it holds every path, symbol name and docstring first line); sensitive names (`.env`, keys) are skipped at walk time |
| Safety | `os.walk(followlinks=False)`, symlinked files skipped, `.git` and other ignored dirs excluded |
| Extraction | `ast.parse` on the raw bytes, symbols with qualified name, kind, span, column and docstring; imports recorded per file |
| Parser failures | recorded as a `file` row with `parsed=0` and a note, symbols cleared, counted in `stats["errors"]` - a file that does not parse is reported, not silently empty |
| Concurrency | `busy_timeout` on the shared index and a `ConcurrentModification` error type |

Gaps against the directive, all recorded rather than papered over: no encoding detection (bytes are decoded
`utf-8/replace`, so a latin-1 file's non-ASCII text is replaced rather than decoded), no JS/TS/Go/Rust/C parsing (the
language-neutral fallback is bounded text search, and no semantic parity is claimed), no call graph, and no LSP.

## 07.3: the query surface (`src/hookbrake/repotools.py`)

| Query | Bounds and provenance |
| --- | --- |
| `symbol_search(query, kind, path_glob, limit, cursor)` | substring match on name and qualified name; reports `matched` vs `returned`, `truncated`, a cursor, and `ambiguous` when the result cannot tell which symbol was meant |
| `read_symbol(path, start, end, expected_hash, include_context)` | re-reads and re-hashes; refuses when `expected_hash` disagrees (`certainty="stale"`) instead of serving a stale span |
| `read_range` | the same path for a span the caller already knows |
| `find_text(pattern, paths, regex, limit, cursor)` | literal by default, regex opt-in, pattern length capped at 200 characters, files over 2 MB skipped, at most 5,000 files opened; a match is `heuristic` provenance by definition |
| `references(name)` | parsed imports as `definite`, text matches as `heuristic`, never merged into one list |
| `relevant_tests(target)` | advisory and labelled so: a name match, not dependency analysis, and the full suite is still required |
| `change_summary(base_revision)` | files whose bytes differ from the index snapshot, by content hash. A `base_revision` is reported **unsupported**: comparing revisions needs the VCS, and approximating it with a path match is exactly the freshness claim this module refuses |
| `locate_error(graph, identity)` | the consumer: asks `selection.files_for_error` for the file, then reads the covering symbol's exact span. No graph evidence means `unknown`, never a text search dressed up as a location |

Every result is a `QueryResult` carrying `matched`, `returned`, `truncated`, `cursor`, `ambiguous`, per-item
`Provenance` (path, span, content hash, freshness, index generation), `bytes_read`, `bytes_emitted`, `elapsed_ms` and a
note. That is 07.4's per-query record, and it is what a later comparison against native `rg`/`sed` has to be built on -
not built now, because no host has been measured.

### The freshness honesty, stated where it bites

`stale_evidence` in P06.6 reports `partial` because a path match is not a content comparison. The same distinction is
enforced here in three places:

- `read_symbol` reports the hash of the bytes it actually returned, per read, not an index generation.
- `change_summary` compares content hashes and refuses the revision question rather than approximating it.
- `find_text` labels its results `heuristic`, so nothing downstream can mistake a grep for a parsed relation.

## 07.3 also asks for a CLI surface

`hookbrake repo` is that surface: `--symbol`, `--read --start --end [--hash] [--context]`, `--find [--regex]`,
`--refs`, `--tests`, `--changes`, `--limit`, `--cursor`, `--json`, `--root`. It goes through the same query functions, so
there is no second code path to drift. Legacy read commands are untouched: nothing about `cat`, `rg`, `sed` or `git`
changed, and no pre-tool transformation was added.

## 07.5: tests

`tests/test_repotools.py`, seventeen rows: ambiguity reported instead of resolved; bounded search with a working cursor;
a symbol read byte-identical to a native read; a read against a wrong hash refused; a hash change with the mtime
restored still detected; path traversal and an out-of-root symlink refused; a sensitive file neither read nor searched;
CRLF and Unicode returned exactly; a deleted file reported `missing`; `matched` vs `returned` with a cursor; an
oversized pattern refused; references split definite/heuristic; advisory tests labelled; `change_summary` by content
hash and refusing the revision claim; `locate_error` asking the selection query and reading the source; `locate_error`
staying `unknown` with no evidence; and the CLI answering the same questions, with a usage error rather than a guess
when no operation is named.

Two bugs the tests caught: `change_summary` re-indexed before comparing, so it could never report a change (now it
compares against the snapshot as it stands); and `symbol_search`'s substring match makes `alpha` match `test_alpha`,
which is why ambiguity is reported rather than resolved.

## Gate status

The P07 gate is **met offline, not live**: queries are grounded in the bytes read for that answer, with spans and hashes
as provenance; freshness is verified per read; permissions and path safety are tested; native reads are unchanged. The
directive also requires source navigation verified live on a supported explicit interface, and no live host has been
measured, so that part is BLOCKED and no coverage or token claim is made.

## Suite

    collected 1811  =  621 + 687 + 503        (chunks, reconciled against the whole-suite collection)
    results   1809 passed, 2 skipped, 5357 subtests
