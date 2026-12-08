"""Graph integrity checks (used by scripts/verify_graph.py and the test suite).

Each check is a bounded read-only query whose expected value is known: duplicated keys, missing
provenance, explicit links without literal evidence, inferences stored as facts, and so on.
"""

from __future__ import annotations

from dataclasses import dataclass

from .connection import GraphStore
from .schema import NODE_KEYS


@dataclass
class Check:
    name: str
    ok: bool
    value: int
    detail: str


def _count(store: GraphStore, cypher: str, params: dict | None = None) -> int:
    rows = store.query(cypher, params)
    return int(rows[0]["c"]) if rows else 0


ZERO_CHECKS: list[tuple[str, str, str]] = [
    ("HAS_TOPIC edges without provenance",
     "MATCH ()-[h:HAS_TOPIC]->() WHERE h.source IS NULL OR h.method IS NULL OR h.confidence IS NULL RETURN count(h) AS c",
     "every topic link records its source, method and confidence"),
    ("Explicit links without literal evidence",
     """MATCH (a)-[x:MENTIONS_PAPER|REFERENCES_REPOSITORY]->(b)
        OPTIONAL MATCH (e:Evidence {id: x.evidence_id})
        WITH x, b, e
        WHERE e IS NULL OR e.evidence_type <> 'explicit_reference'
           OR NOT (e.ref_value = b.arxiv_id OR e.ref_value = b.doi OR e.ref_value = b.full_name_lc)
        RETURN count(x) AS c""",
     "REFERENCES_REPOSITORY / MENTIONS_PAPER exist only where a source literally contains the identifier"),
    ("Explicit links with wrong endpoint labels",
     """MATCH (a)-[x:REFERENCES_REPOSITORY]->(b) WHERE NOT (a:Paper AND b:Repository) RETURN count(x) AS c""",
     "REFERENCES_REPOSITORY always goes Paper -> Repository"),
    ("CITES edges not in the reference list",
     """MATCH (a:Paper)-[c:CITES]->(b:Paper)
        WHERE a.referenced_works IS NULL OR NOT b.openalex_id IN a.referenced_works RETURN count(c) AS c""",
     "every citation comes from OpenAlex referenced_works"),
    ("Evidence not attached to an entity",
     "MATCH (e:Evidence) WHERE NOT EXISTS { (e)-[:ABOUT]->() } RETURN count(e) AS c",
     "every evidence excerpt says what it is about"),
    ("Discoveries not tied to an investigation",
     "MATCH (d:Discovery) WHERE NOT EXISTS { (d)-[:FOUND_DURING]->(:Investigation) } RETURN count(d) AS c",
     "every inference records when it was found"),
    ("Topic-bridge discoveries claiming certainty",
     "MATCH (d:Discovery {kind: 'topic_bridge'}) WHERE d.confidence >= 1.0 OR d.method <> 'shared_normalized_topics' RETURN count(d) AS c",
     "shared topics are stored as inferences with confidence < 1, never as facts"),
    ("Topic-bridge discoveries without topics",
     "MATCH (d:Discovery {kind: 'topic_bridge'}) WHERE NOT EXISTS { (d)-[:VIA]->(:Topic) } RETURN count(d) AS c",
     "a thematic connection names the topics it rests on"),
    ("Completed investigations without discovered entities",
     "MATCH (i:Investigation {status: 'completed'}) WHERE NOT EXISTS { (i)-[:DISCOVERED]->() } RETURN count(i) AS c",
     "every completed investigation is linked to the sources it retrieved"),
    ("Papers / repositories without source metadata",
     "MATCH (n) WHERE (n:Paper OR n:Repository) AND (n.source IS NULL OR n.retrieved_at IS NULL OR n.url IS NULL) RETURN count(n) AS c",
     "every source entity records where and when it was retrieved"),
]


def run_checks(store: GraphStore) -> list[Check]:
    checks: list[Check] = []
    for label, key in NODE_KEYS.items():
        dupes = _count(store, f"MATCH (n:{label}) WHERE n.{key} IS NOT NULL WITH n.{key} AS k, count(*) AS n "
                              f"WHERE n > 1 RETURN count(k) AS c")
        missing = _count(store, f"MATCH (n:{label}) WHERE n.{key} IS NULL RETURN count(n) AS c")
        checks.append(Check(f"{label} keys unique and present", dupes == 0 and missing == 0, dupes + missing,
                            f"{label}.{key} identifies each node exactly once"))
    for name, cypher, detail in ZERO_CHECKS:
        value = _count(store, cypher)
        checks.append(Check(name, value == 0, value, detail))
    return checks


def graph_summary(store: GraphStore) -> dict:
    counts = store.counts()
    investigations = store.query(
        "MATCH (i:Investigation) RETURN i.status AS status, count(*) AS c ORDER BY status")
    return {"nodes": counts["nodes"], "relationships": counts["relationships"],
            "investigations": {r["status"]: r["c"] for r in investigations}}
