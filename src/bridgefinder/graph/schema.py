"""Graph schema: labels, relationship types, uniqueness constraints and indexes."""

from __future__ import annotations

from .connection import GraphStore

NODE_KEYS: dict[str, str] = {
    "Investigation": "id",
    "Paper": "openalex_id",
    "Author": "openalex_id",
    "Institution": "openalex_id",
    "Topic": "canonical_id",
    "Repository": "github_id",
    "Account": "github_id",
    "Evidence": "id",
    "Discovery": "id",
}

RELATIONSHIPS: dict[str, str] = {
    "DISCOVERED": "(Investigation)-[:DISCOVERED]->(Paper|Repository)  retrieved during the investigation",
    "FOCUSED_ON": "(Investigation)-[:FOCUSED_ON]->(Topic)  topics the question is about (extension)",
    "AUTHORED_BY": "(Paper)-[:AUTHORED_BY]->(Author)  OpenAlex authorship",
    "AFFILIATED_WITH": "(Author)-[:AFFILIATED_WITH]->(Institution)  OpenAlex authorship institution",
    "HAS_TOPIC": "(Paper|Repository)-[:HAS_TOPIC]->(Topic)  source label or literal vocabulary match",
    "CITES": "(Paper)-[:CITES]->(Paper)  OpenAlex referenced_works",
    "OWNED_BY": "(Repository)-[:OWNED_BY]->(Account)  GitHub owner",
    "REFERENCES_REPOSITORY": "(Paper)-[:REFERENCES_REPOSITORY]->(Repository)  repo URL written in the paper record",
    "MENTIONS_PAPER": "(Repository)-[:MENTIONS_PAPER]->(Paper)  arXiv id / DOI written in the README (extension)",
    "ABOUT": "(Evidence)-[:ABOUT]->(Paper|Repository)  which entity an evidence excerpt describes (extension)",
    "SUPPORTED_BY": "(Discovery)-[:SUPPORTED_BY]->(Evidence)",
    "FOUND_DURING": "(Discovery)-[:FOUND_DURING]->(Investigation)",
    "CONNECTS": "(Discovery)-[:CONNECTS]->(Paper|Repository|Author)  endpoints of an inferred connection (extension)",
    "VIA": "(Discovery)-[:VIA]->(Topic|Paper)  intermediate nodes of an inferred connection (extension)",
}

# Relationship types that carry knowledge (used for traversal). Bookkeeping edges
# (DISCOVERED, FOUND_DURING, SUPPORTED_BY, ABOUT, CONNECTS, VIA) are excluded so paths
# explain the world, not the agent's own logs.
KNOWLEDGE_RELS = "HAS_TOPIC|CITES|AUTHORED_BY|AFFILIATED_WITH|REFERENCES_REPOSITORY|MENTIONS_PAPER|OWNED_BY"
# Sourced facts only (no shared-topic hops): paths over these are "documented" chains.
FACTUAL_RELS = "CITES|AUTHORED_BY|AFFILIATED_WITH|REFERENCES_REPOSITORY|MENTIONS_PAPER|OWNED_BY"

SECONDARY_INDEXES = [
    ("repo_full_name", "Repository", "full_name_lc"),
    ("paper_doi", "Paper", "doi"),
    ("paper_arxiv", "Paper", "arxiv_id"),
    ("investigation_created", "Investigation", "created_at"),
]


def schema_statements() -> list[str]:
    stmts = [
        f"CREATE CONSTRAINT {label.lower()}_key IF NOT EXISTS FOR (n:{label}) REQUIRE n.{key} IS UNIQUE"
        for label, key in NODE_KEYS.items()
    ]
    stmts += [f"CREATE INDEX {name} IF NOT EXISTS FOR (n:{label}) ON (n.{prop})" for name, label, prop in SECONDARY_INDEXES]
    return stmts


def ensure_schema(store: GraphStore) -> None:
    """Idempotent: safe to call on every start; never drops anything."""
    for stmt in schema_statements():
        store.query(stmt)
