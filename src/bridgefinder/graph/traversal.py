"""Bounded graph traversal: path search and subgraph extraction for visualization.

All expansion is capped (hop counts, per-query LIMITs, total node budget). There is no
open-ended "expand everything" operation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .connection import GraphStore
from .queries import shortest_path_query
from .schema import FACTUAL_RELS, KNOWLEDGE_RELS


@dataclass
class Subgraph:
    nodes: dict[str, dict] = field(default_factory=dict)
    edges: dict[tuple[str, str, str], dict] = field(default_factory=dict)
    max_nodes: int = 180

    def add_node(self, node_id: str, label: str, name: str, **props) -> bool:
        if node_id in self.nodes:
            self.nodes[node_id].update({k: v for k, v in props.items() if v is not None})
            return True
        if len(self.nodes) >= self.max_nodes:
            return False
        self.nodes[node_id] = {"id": node_id, "label": label, "name": name or "?", **{k: v for k, v in props.items() if v is not None}}
        return True

    def add_edge(self, source: str, target: str, rel_type: str, **props) -> None:
        if source in self.nodes and target in self.nodes:
            self.edges[(source, target, rel_type)] = {"source": source, "target": target, "type": rel_type, **props}

    def merge(self, other: "Subgraph") -> None:
        for n in other.nodes.values():
            self.add_node(n["id"], n["label"], n["name"], **{k: v for k, v in n.items() if k not in {"id", "label", "name"}})
        for e in other.edges.values():
            self.add_edge(e["source"], e["target"], e["type"], **{k: v for k, v in e.items() if k not in {"source", "target", "type"}})

    def to_dict(self) -> dict:
        return {"nodes": list(self.nodes.values()), "edges": list(self.edges.values())}


NODE_VIEW = """{id: elementId(n), label: labels(n)[0], name: coalesce(n.title, n.full_name, n.name, n.login, n.query, n.id),
 key: coalesce(n.openalex_id, n.canonical_id, toString(n.github_id), n.id), url: n.url, year: n.publication_year,
 stars: n.stars, generic: n.generic, cited_by_count: n.cited_by_count}"""


def _nv(var: str) -> str:
    return NODE_VIEW.replace("(n)", f"({var})").replace("n.", f"{var}.")


SCOPE = f"""
MATCH (i:Investigation {{id: $id}})-[d:DISCOVERED]->(n)
RETURN {_nv('n')} AS node, d.role AS role
ORDER BY d.rank
LIMIT 60
"""

SCOPE_TOPICS = f"""
MATCH (i:Investigation {{id: $id}})-[:DISCOVERED]->(x)-[h:HAS_TOPIC]->(t:Topic)
WITH t, collect({{src: elementId(x), method: h.method, confidence: h.confidence}}) AS links
WHERE size(links) >= 2 OR EXISTS {{ (:Investigation {{id: $id}})-[:FOCUSED_ON]->(t) }}
RETURN {_nv('t')} AS node, links
ORDER BY size(links) DESC
LIMIT $topic_limit
"""

SCOPE_CITATIONS = f"""
MATCH (i:Investigation {{id: $id}})-[:DISCOVERED]->(a:Paper)-[c:CITES]->(b:Paper)
RETURN elementId(a) AS src, {_nv('b')} AS node, c.source AS source
LIMIT 150
"""

SCOPE_AUTHORS = f"""
MATCH (i:Investigation {{id: $id}})-[:DISCOVERED]->(p:Paper)-[:AUTHORED_BY]->(a:Author)
WITH a, collect(elementId(p)) AS papers
WHERE size(papers) >= 2
RETURN {_nv('a')} AS node, papers
LIMIT 25
"""

SCOPE_EXPLICIT = f"""
MATCH (i:Investigation {{id: $id}})-[:DISCOVERED]->(x)
MATCH (x)-[e:REFERENCES_REPOSITORY|MENTIONS_PAPER]-(y)
RETURN elementId(startNode(e)) AS src, elementId(endNode(e)) AS dst, type(e) AS type, e.excerpt AS excerpt,
       {_nv('y')} AS node
LIMIT 60
"""

SCOPE_OWNERS = f"""
MATCH (i:Investigation {{id: $id}})-[:DISCOVERED]->(r:Repository)-[:OWNED_BY]->(a:Account)
WITH a, collect(elementId(r)) AS repos
WHERE size(repos) >= 2
RETURN {_nv('a')} AS node, repos
LIMIT 15
"""

SCOPE_PREVIOUS = f"""
MATCH (i:Investigation {{id: $id}})-[:DISCOVERED]->(x)<-[:DISCOVERED]-(prev:Investigation)
WHERE prev.id <> $id
WITH prev, collect(elementId(x))[..25] AS shared
RETURN {_nv('prev')} AS node, shared
LIMIT 5
"""

NEIGHBORHOOD = f"""
MATCH (n) WHERE elementId(n) = $node_id
OPTIONAL MATCH (n)-[r]-(m)
WHERE NOT m:Evidence AND NOT m:Discovery
WITH n, r, m
LIMIT $limit
RETURN {_nv('n')} AS center, collect({{rel: type(r), src: elementId(startNode(r)), node: {_nv('m')}}}) AS neighbors
"""

OVERVIEW = f"""
MATCH (n)
WHERE (n:Paper OR n:Repository OR n:Topic OR n:Investigation)
WITH n, COUNT {{ (n)--() }} AS degree
WHERE NOT n:Topic OR (degree >= $min_topic_degree AND NOT coalesce(n.generic, false))
RETURN {_nv('n')} AS node, degree
ORDER BY degree DESC
LIMIT $limit
"""

OVERVIEW_EDGES = """
MATCH (a)-[r:HAS_TOPIC|CITES|REFERENCES_REPOSITORY|MENTIONS_PAPER|DISCOVERED]->(b)
WHERE elementId(a) IN $ids AND elementId(b) IN $ids
RETURN elementId(a) AS src, elementId(b) AS dst, type(r) AS type
LIMIT 800
"""


def _add(sub: Subgraph, node: dict | None, **extra) -> bool:
    if not node or not node.get("id"):
        return False
    props = {k: v for k, v in node.items() if k not in {"id", "label", "name"}}
    props.update(extra)
    return sub.add_node(node["id"], node["label"], node.get("name") or "?", **props)


def investigation_subgraph(store: GraphStore, inv_id: str, *, include_previous: bool = True,
                           topic_limit: int = 45, max_nodes: int = 180) -> Subgraph:
    sub = Subgraph(max_nodes=max_nodes)
    for row in store.query(SCOPE, {"id": inv_id}):
        _add(sub, row["node"], role=row.get("role"))
    for row in store.query(SCOPE_TOPICS, {"id": inv_id, "topic_limit": topic_limit}):
        if _add(sub, row["node"]):
            for link in row["links"]:
                sub.add_edge(link["src"], row["node"]["id"], "HAS_TOPIC", method=link.get("method"), confidence=link.get("confidence"))
    for row in store.query(SCOPE_EXPLICIT, {"id": inv_id}):
        if _add(sub, row["node"]):
            sub.add_edge(row["src"], row["dst"], row["type"], excerpt=row.get("excerpt"))
    for row in store.query(SCOPE_CITATIONS, {"id": inv_id}):
        if _add(sub, row["node"]):
            sub.add_edge(row["src"], row["node"]["id"], "CITES")
    for row in store.query(SCOPE_AUTHORS, {"id": inv_id}):
        if _add(sub, row["node"]):
            for pid in row["papers"]:
                sub.add_edge(pid, row["node"]["id"], "AUTHORED_BY")
    for row in store.query(SCOPE_OWNERS, {"id": inv_id}):
        if _add(sub, row["node"]):
            for rid in row["repos"]:
                sub.add_edge(rid, row["node"]["id"], "OWNED_BY")
    if include_previous:
        for row in store.query(SCOPE_PREVIOUS, {"id": inv_id}):
            if _add(sub, row["node"], previous=True):
                for xid in row["shared"]:
                    sub.add_edge(row["node"]["id"], xid, "DISCOVERED", previous=True)
    return sub


def neighborhood(store: GraphStore, node_id: str, *, limit: int = 40) -> Subgraph:
    sub = Subgraph(max_nodes=limit + 1)
    rows = store.query(NEIGHBORHOOD, {"node_id": node_id, "limit": int(limit)})
    if not rows:
        return sub
    center = rows[0]["center"]
    _add(sub, center, center=True)
    for nb in rows[0]["neighbors"]:
        if nb.get("node") and nb["node"].get("id") and _add(sub, nb["node"]):
            src = nb["src"]
            other = nb["node"]["id"]
            if src == center["id"]:
                sub.add_edge(center["id"], other, nb["rel"])
            else:
                sub.add_edge(other, center["id"], nb["rel"])
    return sub


def overview(store: GraphStore, *, limit: int = 150, min_topic_degree: int = 3) -> Subgraph:
    sub = Subgraph(max_nodes=limit)
    for row in store.query(OVERVIEW, {"limit": int(limit), "min_topic_degree": int(min_topic_degree)}):
        _add(sub, row["node"], degree=row["degree"])
    ids = list(sub.nodes)
    for row in store.query(OVERVIEW_EDGES, {"ids": ids}):
        sub.add_edge(row["src"], row["dst"], row["type"])
    return sub


def shortest_paths(store: GraphStore, pairs: Iterable[tuple[str, int]], *, max_hops: int = 5,
                   factual_only: bool = False) -> list[dict]:
    """Shortest knowledge path for each (paper_id, repo_id) pair; generic topics are excluded
    so a path cannot 'connect' things merely because both mention e.g. LLMs."""
    cypher = shortest_path_query(max_hops, FACTUAL_RELS if factual_only else KNOWLEDGE_RELS)
    out = []
    for paper_id, repo_id in pairs:
        rows = store.query(cypher, {"paper_id": paper_id, "repo_id": int(repo_id)})
        if rows and rows[0].get("nodes"):
            out.append({"paper_id": paper_id, "repo_id": int(repo_id), **rows[0]})
    return out
