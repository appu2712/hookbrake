"""Semantic information graph over the session's artifacts: what a stored output contains, and what else says the same.

P06's second half. The graph is built from the artifact index that the compactor already writes - no new collection, no
model call, no network, no repository scraping - and it answers one question that nothing else in the product answers:
*which other stored outputs in this session are talking about the same failing thing?* That is the consumer it did not
have.

Shape:

    artifact(hb-...) --contains--> event(<identity>) --at--> file(<path>)
    artifact(hb-...) --shares--> artifact(hb-...)      (same failing identity in both)

Everything is bounded and deterministic: a fixed artifact cap, a fixed event cap per artifact, a fixed node and edge
cap, and every list sorted before it is returned, so two builds of the same store produce the same graph. When a cap
bites, `truncated` says so rather than the graph pretending to be complete.

Privacy: labels are handles, identities and file paths as they appear in the stored text. No environment, no user home,
no absolute paths from outside the stored output.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

MAX_ARTIFACTS = 200
MAX_EVENTS_PER_ARTIFACT = 500
MAX_NODES = 5000
MAX_EDGES = 20000
MAX_LABEL = 120


@dataclass(frozen=True)
class Node:
    id: str
    kind: str          # artifact | event | file
    label: str


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    relation: str      # contains | at | shares


@dataclass
class Graph:
    nodes: Dict[str, Node] = field(default_factory=dict)
    edges: List[Edge] = field(default_factory=list)
    truncated: bool = False
    artifacts: int = 0

    def neighbours(self, node_id: str, relation: Optional[str] = None) -> List[str]:
        out = []
        for e in self.edges:
            if relation is not None and e.relation != relation:
                continue
            if e.src == node_id:
                out.append(e.dst)
            elif e.dst == node_id and relation is None:
                out.append(e.src)
        return sorted(set(out))

    def siblings(self, handle: str, limit: int = 5) -> List[Tuple[str, int]]:
        """Other artifacts that share at least one failing identity with this one, most shared first."""
        mine = {e.dst for e in self.edges if e.src == "artifact:" + handle and e.relation == "contains"}
        counts: Dict[str, int] = {}
        for e in self.edges:
            if e.relation != "shares":
                continue
            if e.src == "artifact:" + handle:
                other = e.dst
            elif e.dst == "artifact:" + handle:
                other = e.src
            else:
                continue
            shared = len(mine & {x.dst for x in self.edges if x.src == other and x.relation == "contains"})
            if shared:
                counts[other.split(":", 1)[1]] = shared
        return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]

    def summary(self) -> Dict[str, object]:
        kinds: Dict[str, int] = {}
        for node in self.nodes.values():
            kinds[node.kind] = kinds.get(node.kind, 0) + 1
        relations: Dict[str, int] = {}
        for edge in self.edges:
            relations[edge.relation] = relations.get(edge.relation, 0) + 1
        return {"artifacts": self.artifacts, "nodes": kinds, "edges": relations, "truncated": self.truncated}


def _clip(text: str) -> str:
    text = (text or "").strip()
    return text if len(text) <= MAX_LABEL else text[:MAX_LABEL] + "…"


def build(artifacts_dir: Path, *, session: Optional[str] = None, limit_artifacts: int = MAX_ARTIFACTS) -> Graph:
    """Build the graph from the artifact index. A missing or unreadable index yields an empty graph, never an error."""
    from .artifacts import index_path

    path = index_path(Path(artifacts_dir))
    graph = Graph()
    if not path.exists():
        return graph
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    except sqlite3.Error:
        return graph
    try:
        query = "SELECT handle, session, command FROM artifact"
        params: Sequence = ()
        if session is not None:
            query += " WHERE session = ?"
            params = (session,)
        query += " ORDER BY created DESC LIMIT ?"
        rows = list(conn.execute(query, (*params, max(1, limit_artifacts))))
        if len(rows) >= limit_artifacts:
            graph.truncated = True
        handles: List[str] = []
        for handle, _session, command in rows:
            handles.append(handle)
            graph.artifacts += 1
            _add(graph, Node("artifact:" + handle, "artifact", handle))
            if command:
                _add(graph, Node("command:" + _clip(command), "command", _clip(command)))
                _add_edge(graph, Edge("artifact:" + handle, "command:" + _clip(command), "produced-by"))
            events = list(conn.execute(
                "SELECT identity, status, path, line FROM event WHERE handle = ? ORDER BY idx LIMIT ?",
                (handle, MAX_EVENTS_PER_ARTIFACT)))
            if len(events) >= MAX_EVENTS_PER_ARTIFACT:
                graph.truncated = True
            for identity, status, epath, line in events:
                if not identity:
                    continue
                # An identity alone is not a key: a parser that extracts only a bare test name would link two
                # unrelated tests with the same name across files. The location is part of the node key when it exists.
                node_id = "event:" + _clip(identity) + ("@" + _clip(epath) if epath else "")
                _add(graph, Node(node_id, "event", _clip(identity)))
                _add_edge(graph, Edge("artifact:" + handle, node_id, "contains"))
                if epath:
                    file_id = "file:" + _clip(epath)
                    _add(graph, Node(file_id, "file", _clip(epath)))
                    _add_edge(graph, Edge(node_id, file_id, "at"))
    finally:
        conn.close()

    # cross-artifact links: same failing identity in two stored outputs
    by_event: Dict[str, List[str]] = {}
    for edge in graph.edges:
        if edge.relation == "contains":
            by_event.setdefault(edge.dst, []).append(edge.src)
    for event_id, artifacts in sorted(by_event.items()):
        if len(artifacts) < 2:
            continue
        artifacts = sorted(artifacts)
        for i, a in enumerate(artifacts):
            for b in artifacts[i + 1:]:
                _add_edge(graph, Edge(a, b, "shares"))
    graph.edges.sort(key=lambda e: (e.relation, e.src, e.dst))
    return graph


def _add(graph: Graph, node: Node) -> None:
    if node.id in graph.nodes:
        return
    if len(graph.nodes) >= MAX_NODES:
        graph.truncated = True
        return
    graph.nodes[node.id] = node


def _add_edge(graph: Graph, edge: Edge) -> None:
    if len(graph.edges) >= MAX_EDGES:
        graph.truncated = True
        return
    if edge not in graph.edges:
        graph.edges.append(edge)


def describe(graph: Graph, handle: Optional[str] = None, limit: int = 5) -> str:
    """One operator-facing paragraph: what is in the graph, and what else shares a failing identity with a handle."""
    s = graph.summary()
    parts = ["%d stored outputs, %d nodes, %d edges" % (s["artifacts"], sum(s["nodes"].values()),
                                                        sum(s["edges"].values()))]
    if s["truncated"]:
        parts.append("truncated at the documented caps")
    if handle:
        sib = graph.siblings(handle, limit=limit)
        if sib:
            parts.append("shares failing ids with " + ", ".join("%s (%d)" % (h, n) for h, n in sib))
        else:
            parts.append("no other stored output shares a failing id with " + handle)
    return "; ".join(parts)
