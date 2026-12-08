"""Discovery records: inferred or derived connections, persisted with evidence and confidence.

Discoveries are how BridgeFinder keeps inferences *separate* from facts. A shared topic never
becomes a factual relationship; it becomes a Discovery (method ``shared_normalized_topics``)
that CONNECTS the two entities, is SUPPORTED_BY concrete Evidence nodes and was FOUND_DURING an
investigation. Discovery ids are content-stable, so re-finding the same connection in a later
investigation re-confirms it instead of duplicating it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..extraction.entities import stable_id, utc_now
from ..graph.connection import GraphStore


@dataclass
class DiscoveryRecord:
    kind: str
    title: str
    explanation: str
    confidence: float
    method: str
    paper_ids: list[str] = field(default_factory=list)
    repo_ids: list[int] = field(default_factory=list)
    via_topic_ids: list[str] = field(default_factory=list)
    via_paper_ids: list[str] = field(default_factory=list)
    author_ids: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    previously_found_in: list[dict] = field(default_factory=list)

    @property
    def id(self) -> str:
        key = (self.kind, sorted(self.paper_ids), sorted(self.repo_ids), sorted(self.via_topic_ids),
               sorted(self.via_paper_ids), sorted(self.author_ids))
        return "disc_" + stable_id(*key)


EVIDENCE_FOR_ENTITIES = """
MATCH (e:Evidence)-[:ABOUT]->(x)
WHERE x.openalex_id IN $paper_ids OR x.github_id IN $repo_ids
RETURN coalesce(x.openalex_id, toString(x.github_id)) AS key, e.id AS id, e.evidence_type AS type
LIMIT 2000
"""

PREVIOUS_FINDINGS = """
MATCH (d:Discovery)-[:FOUND_DURING]->(i:Investigation)
WHERE d.id IN $ids AND i.id <> $inv_id
RETURN d.id AS id, collect({id: i.id, query: i.query})[..3] AS investigations
"""

UPSERT_DISCOVERIES = """
MATCH (inv:Investigation {id: $inv_id})
UNWIND $rows AS row
MERGE (d:Discovery {id: row.id})
ON CREATE SET d.created_at = $now, d.kind = row.kind, d.times_confirmed = 0
SET d.title = row.title, d.explanation = row.explanation, d.confidence = row.confidence, d.method = row.method,
    d.last_confirmed_at = $now, d.times_confirmed = coalesce(d.times_confirmed, 0) + 1
MERGE (d)-[f:FOUND_DURING]->(inv)
SET f.at = $now
"""

LINK_DISCOVERY_PAPERS = """
UNWIND $rows AS row
MATCH (d:Discovery {id: row.id})
UNWIND row.paper_ids AS pid
MATCH (p:Paper {openalex_id: pid})
MERGE (d)-[:CONNECTS]->(p)
"""

LINK_DISCOVERY_REPOS = """
UNWIND $rows AS row
MATCH (d:Discovery {id: row.id})
UNWIND row.repo_ids AS rid
MATCH (r:Repository {github_id: rid})
MERGE (d)-[:CONNECTS]->(r)
"""

LINK_DISCOVERY_AUTHORS = """
UNWIND $rows AS row
MATCH (d:Discovery {id: row.id})
UNWIND row.author_ids AS aid
MATCH (a:Author {openalex_id: aid})
MERGE (d)-[:CONNECTS]->(a)
"""

LINK_DISCOVERY_TOPICS = """
UNWIND $rows AS row
MATCH (d:Discovery {id: row.id})
UNWIND row.via_topic_ids AS tid
MATCH (t:Topic {canonical_id: tid})
MERGE (d)-[:VIA]->(t)
"""

LINK_DISCOVERY_VIA_PAPERS = """
UNWIND $rows AS row
MATCH (d:Discovery {id: row.id})
UNWIND row.via_paper_ids AS pid
MATCH (p:Paper {openalex_id: pid})
MERGE (d)-[:VIA]->(p)
"""

LINK_DISCOVERY_EVIDENCE = """
UNWIND $rows AS row
MATCH (d:Discovery {id: row.id})
UNWIND row.evidence_ids AS eid
MATCH (e:Evidence {id: eid})
MERGE (d)-[:SUPPORTED_BY]->(e)
"""


def evidence_index(store: GraphStore, paper_ids: list[str], repo_ids: list[int]) -> dict[str, list[dict]]:
    index: dict[str, list[dict]] = {}
    for row in store.query(EVIDENCE_FOR_ENTITIES, {"paper_ids": paper_ids, "repo_ids": repo_ids}):
        index.setdefault(row["key"], []).append({"id": row["id"], "type": row["type"]})
    return index


def pick_evidence(index: dict[str, list[dict]], key: str, types: tuple[str, ...]) -> list[str]:
    return [e["id"] for e in index.get(key, []) if e["type"] in types][:2]


def persist_discoveries(store: GraphStore, inv_id: str, discoveries: list[DiscoveryRecord]) -> dict:
    if not discoveries:
        return {"written": 0, "reconfirmed": 0}
    ids = [d.id for d in discoveries]
    previous = {r["id"]: r["investigations"] for r in store.query(PREVIOUS_FINDINGS, {"ids": ids, "inv_id": inv_id})}
    for d in discoveries:
        d.previously_found_in = previous.get(d.id, [])
    rows = [{
        "id": d.id, "kind": d.kind, "title": d.title, "explanation": d.explanation, "confidence": d.confidence,
        "method": d.method, "paper_ids": d.paper_ids, "repo_ids": d.repo_ids, "author_ids": d.author_ids,
        "via_topic_ids": d.via_topic_ids, "via_paper_ids": d.via_paper_ids, "evidence_ids": d.evidence_ids,
    } for d in discoveries]
    store.write_transaction([
        (UPSERT_DISCOVERIES, {"inv_id": inv_id, "rows": rows, "now": utc_now()}),
        (LINK_DISCOVERY_PAPERS, {"rows": rows}),
        (LINK_DISCOVERY_REPOS, {"rows": rows}),
        (LINK_DISCOVERY_AUTHORS, {"rows": rows}),
        (LINK_DISCOVERY_TOPICS, {"rows": rows}),
        (LINK_DISCOVERY_VIA_PAPERS, {"rows": rows}),
        (LINK_DISCOVERY_EVIDENCE, {"rows": rows}),
    ])
    return {"written": len(rows), "reconfirmed": sum(1 for d in discoveries if d.previously_found_in)}
