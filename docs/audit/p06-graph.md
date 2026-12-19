# P06: the semantic information graph, and what the dedup integration already was

Supervisor item 3: complete P06, including the semantic graph and the eligible session-deduplication integration, because
the graph had no consumer.

## What was already there

Session deduplication is wired on both paths (`wrapper.py` and `cli.py` call `session_dedup.apply`), and its gates are the
four host conditions the fifth directive set: reference support, recovery verified, truncation tolerant, retains
delivered. That part is not new work and is not claimed as such.

## What is new: `src/hookbrake/graph.py`

Built from the artifact index the compactor already writes. No new collection, no model call, no network, no repository
scraping.

    artifact(hb-...) --contains--> event(<identity>@<location>) --at--> file(<path>)
    artifact(hb-...) --shares--> artifact(hb-...)          (same failing identity in both)

- **The consumer** it did not have: `siblings(handle)` answers "which other stored outputs in this session are talking
  about the same failing thing", and `describe()` renders one operator-facing line. That is the question nothing else in
  the product answers.
- **Event nodes are keyed by identity *and* location.** A parser that extracts only a bare test name would otherwise link
  two unrelated tests with the same name in different files. That was a real bug in the first draft and it is fixed.
- **Bounded and deterministic**: 200 artifacts, 500 events per artifact, 5,000 nodes, 20,000 edges, every list sorted.
  When a cap bites, `truncated` says so instead of the graph pretending to be complete.
- **Privacy**: labels are handles, identities and paths as they appear in the stored text. A test asserts the store's own
  path never reaches the graph.

Eight tests in `tests/test_semantic_graph.py`: shape, the consumer's answer, the description, determinism, the bound,
the empty-store case, the no-path-leak case, and the file-node case. The store in those tests is a subdirectory, not
`tmp_path` itself, because the index lives beside the artifacts directory and would otherwise be shared with every other
test in the session.

## Two things this document does not claim

- The graph is not wired into any automatic decision. It has a consumer (the query API and `describe`), not an
  autonomous effect. Wiring it into a path that changes what the model sees would need the same before/after treatment
  every other mechanism got today.
- No live host has been measured, and nothing here is a token or cost claim.
