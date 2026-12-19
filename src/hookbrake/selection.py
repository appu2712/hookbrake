"""P06.6: selection queries over the graph and the exposure records.

Every answer here carries its provenance and its uncertainty, because the directive is explicit that a graph
relationship is not task relevance and that an unobserved link must not be presented as a fact. So each result is a
dataclass with `evidence` (where the answer came from), `certainty` (`exact` / `partial` / `unknown`) and, where it
applies, `permitted` - whether native retrieval should still be allowed because the graph does not know.

The five questions are the directive's own:

1. what file corresponds to an observed error
2. which earlier evidence is stale because a file changed
3. which stored outputs are relevant to a failing thing
4. what has already been delivered and is still available
5. what is missing, unknown or mandatory

Nothing here changes what the model sees. These are local controller queries: the directive's own rule is that a compact
view is built only if explicitly requested or live-proven, and no live host has been measured.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from . import graph as _graph
from . import session_dedup as _dedup

EXACT = "exact"
PARTIAL = "partial"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Answer:
    """One answer, with the evidence behind it and what it does not know."""

    question: str
    items: Tuple[str, ...]
    evidence: Tuple[str, ...] = ()
    certainty: str = UNKNOWN
    note: str = ""
    permitted: Tuple[str, ...] = ("native-retrieval",)

    @property
    def empty(self) -> bool:
        return not self.items


def _file_nodes(graph: _graph.Graph) -> Dict[str, str]:
    return {n.id: n.label for n in graph.nodes.values() if n.kind == "file"}


def _event_nodes(graph: _graph.Graph) -> Dict[str, str]:
    return {n.id: n.label for n in graph.nodes.values() if n.kind == "event"}


def files_for_error(graph: _graph.Graph, needle: str) -> Answer:
    """Which file an observed error points at.

    The link is `event -> file` from the stored artifact, so it is exact for what was stored and silent about anything
    the parsers did not extract. A miss is `unknown`, never "no file".
    """
    needle = (needle or "").strip()
    if not needle:
        return Answer("files_for_error", (), certainty=UNKNOWN, note="no identity given")
    events = {nid: label for nid, label in _event_nodes(graph).items() if needle in label}
    if not events:
        return Answer("files_for_error", (), certainty=UNKNOWN,
                      note="no stored evidence mentions this identity; the graph is not a source index")
    files: Set[str] = set()
    evidence: List[str] = []
    for nid in events:
        for dst in graph.neighbours(nid, "at"):
            label = _file_nodes(graph).get(dst)
            if label:
                files.add(label)
                evidence.append(f"{nid} -at-> {dst}")
    certainty = EXACT if files else PARTIAL
    note = "" if files else "the event was stored without a file location, so the location is unknown"
    return Answer("files_for_error", tuple(sorted(files)), tuple(sorted(evidence)[:8]), certainty, note)


def stale_evidence(graph: _graph.Graph, changed: Iterable[str]) -> Answer:
    """Which earlier evidence is stale because a file it refers to has changed.

    The test is a path match against the file nodes the artifacts recorded. That is `partial` by construction: it says
    the evidence *mentioned* a file that has since changed, not that the change affected what the evidence shows. A
    content-hash comparison would be stronger and is not available from the artifact index, which stores the whole
    payload rather than per-file hashes.
    """
    changed_set = {c.strip() for c in changed if c and c.strip()}
    if not changed_set:
        return Answer("stale_evidence", (), certainty=UNKNOWN, note="no changed paths given")
    hits: Set[str] = set()
    evidence: List[str] = []
    for dst, label in _file_nodes(graph).items():
        if label in changed_set:
            for src in graph.neighbours(dst):
                if src.startswith("event:"):
                    for art in graph.neighbours(src):
                        if art.startswith("artifact:"):
                            hits.add(art.split(":", 1)[1])
                            evidence.append(f"{dst} changed -> {src} -> {art}")
    certainty = PARTIAL if hits else EXACT
    note = ("a path match, not a content comparison: the evidence mentioned a changed file, which does not prove the "
            "change affected it") if hits else "no stored evidence refers to the changed paths"
    return Answer("stale_evidence", tuple(sorted(hits)), tuple(sorted(evidence)[:8]), certainty, note)


def relevant_artifacts(graph: _graph.Graph, identity: str, limit: int = 5) -> Answer:
    """Which stored outputs talk about the same failing thing, most shared first. The graph's own consumer."""
    identity = (identity or "").strip()
    if not identity:
        return Answer("relevant_artifacts", (), certainty=UNKNOWN, note="no identity given")
    scored: List[Tuple[str, int]] = []
    for nid, label in _event_nodes(graph).items():
        if identity in label:
            # `contains` runs artifact -> event, so the artifact side is the undirected neighbour that is an artifact.
            for art in graph.neighbours(nid):
                if not art.startswith("artifact:"):
                    continue
                handle = art.split(":", 1)[1]
                scored.append((handle, len(graph.siblings(handle, limit=50))))
    if not scored:
        return Answer("relevant_artifacts", (), certainty=UNKNOWN, note="no stored output mentions this identity")
    ranked = sorted({h: c for h, c in scored}.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return Answer("relevant_artifacts", tuple(h for h, _ in ranked),
                  tuple(f"{h} shares {c} failing identity(ies)" for h, c in ranked),
                  EXACT, "ranked by shared failing identities, not by task relevance")


def delivered_and_available(store: _dedup.SessionStore, session_id: str) -> Answer:
    """What has already been delivered to this session and is still available, with the route back where one exists."""
    records = store.exposures(session_id)
    if not records:
        return Answer("delivered_and_available", (), certainty=UNKNOWN, note="this session has no exposure records")
    available = [r for r in records if r.availability == _dedup.AVAILABLE]
    items = tuple(f"{r.exposure_id}: {r.chars:,} chars, {r.representation}"
                  + (f", recover with {r.recovery}" if r.recovery else "") for r in available)
    unknown = [r for r in records if r.availability != _dedup.AVAILABLE]
    note = ""
    if unknown:
        note = (f"{len(unknown)} further exposure(s) are {unknown[0].availability} or unknown, so they are not offered "
                "as available")
    certainty = EXACT if available and not unknown else (PARTIAL if available else UNKNOWN)
    return Answer("delivered_and_available", items, tuple(r.exposure_id for r in available), certainty, note)


def missing_or_unknown(graph: _graph.Graph, store: Optional[_dedup.SessionStore] = None,
                       session_id: str = "", mandatory: Sequence[str] = ()) -> Answer:
    """What is unknown, and which of the mandatory items have no evidence behind them.

    `mandatory` is the caller's list - requirement ids the task says must be answered - and this query only reports
    whether anything in the store supports each one. It never decides that a requirement is satisfied: an absence of
    evidence is reported as missing, and an unobserved link keeps native retrieval permitted.
    """
    gaps: List[str] = []
    evidence: List[str] = []
    if graph.truncated:
        gaps.append("the graph is truncated, so anything past the caps is unknown")
    if not graph.artifacts:
        gaps.append("no stored artifacts, so nothing can be answered from evidence")
    for req in mandatory:
        req = (req or "").strip()
        if not req:
            continue
        if not any(req in label for label in _event_nodes(graph).values()) and not any(
                req in label for label in _file_nodes(graph).values()):
            gaps.append(f"{req}: no stored evidence mentions it")
        else:
            evidence.append(f"{req}: mentioned in stored evidence")
    if store is not None and session_id:
        unknown = [r for r in store.exposures(session_id) if r.availability != _dedup.AVAILABLE]
        if unknown:
            gaps.append(f"{len(unknown)} delivered payload(s) have unknown or pruned availability")
    certainty = UNKNOWN if gaps else EXACT
    return Answer("missing_or_unknown", tuple(gaps), tuple(evidence), certainty,
                  "absence of evidence is not evidence of absence; native retrieval stays permitted")
