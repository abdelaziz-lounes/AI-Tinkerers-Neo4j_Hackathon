"""Idempotent ingestion of investigation results into Relate.

* Every node is MERGEd on its stable external key (OpenAlex id, GitHub id, canonical topic id,
  content-hash evidence id), so re-running an investigation never duplicates knowledge.
* Every relationship carries provenance (``source``, ``method``, ``confidence``).
* Explicit cross-references are created *only* from Evidence records that literally contain an
  identifier (repo URL in a paper record, arXiv id / DOI in a README). This linking runs over
  the whole graph, so a README ingested last week links to a paper ingested today.
* After writing, :meth:`GraphIngestor.verify` reads back what should exist.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..extraction.entities import EvidenceRecord, PaperRecord, RepositoryRecord, SearchPlan, utc_now
from ..extraction.normalization import get_controlled_topic, topic_aliases
from .connection import GraphStore


def _clean(props: dict) -> dict:
    """Relate MERGE rejects nulls and SET null deletes; drop them before writing."""
    return {k: v for k, v in props.items() if v is not None}


def _topic_row(kind_key: str, t) -> dict:
    controlled = get_controlled_topic(t.canonical_id) is not None
    return {
        "key": kind_key,
        "canonical_id": t.canonical_id,
        "name": t.name,
        "aliases": topic_aliases(t.canonical_id) if controlled else [t.raw_label.lower()],
        "raw_label": t.raw_label,
        "generic": t.generic,
        "controlled": controlled,
        "source": t.source,
        "method": t.method,
        "confidence": t.confidence,
        "evidence": t.evidence_excerpt or "",
    }


# ----------------------------------------------------------------------------- Cypher
UPSERT_INVESTIGATION = """
MERGE (i:Investigation {id: $id})
ON CREATE SET i.created_at = $now
SET i.query = $query, i.status = $status, i.main_topic = $main_topic, i.plan_json = $plan_json, i.updated_at = $now
"""

LINK_FOCUS_TOPICS = """
MATCH (i:Investigation {id: $id})
UNWIND $topics AS f
MERGE (t:Topic {canonical_id: f.canonical_id})
ON CREATE SET t.name = f.name, t.aliases = f.aliases, t.generic = f.generic, t.controlled = f.controlled, t.first_seen_at = $now
MERGE (i)-[r:FOCUSED_ON]->(t)
SET r.source = 'query_understanding'
"""

UPSERT_PAPERS = """
MATCH (inv:Investigation {id: $inv_id})
UNWIND $rows AS row
MERGE (p:Paper {openalex_id: row.openalex_id})
ON CREATE SET p.first_seen_at = $now, p.first_investigation = $inv_id
SET p += row.props, p.last_seen_at = $now
MERGE (inv)-[d:DISCOVERED]->(p)
SET d.rank = row.rank, d.role = row.role, d.relevance = row.relevance, d.source = 'openalex'
"""

UPSERT_AUTHORSHIPS = """
UNWIND $rows AS row
MATCH (p:Paper {openalex_id: row.paper_id})
MERGE (a:Author {openalex_id: row.author_id})
ON CREATE SET a.first_seen_at = $now
SET a.name = row.name, a.orcid = coalesce(row.orcid, a.orcid)
MERGE (p)-[r:AUTHORED_BY]->(a)
SET r.position = row.position, r.source = 'openalex.authorships'
"""

UPSERT_AFFILIATIONS = """
UNWIND $rows AS row
MATCH (a:Author {openalex_id: row.author_id})
MERGE (i:Institution {openalex_id: row.institution_id})
SET i.name = row.name, i.country = coalesce(row.country, i.country)
MERGE (a)-[r:AFFILIATED_WITH]->(i)
SET r.source = 'openalex.authorships', r.via_paper = row.paper_id
"""

UPSERT_PAPER_TOPICS = """
UNWIND $rows AS row
MATCH (p:Paper {openalex_id: row.key})
MERGE (t:Topic {canonical_id: row.canonical_id})
ON CREATE SET t.name = row.name, t.aliases = row.aliases, t.generic = row.generic, t.controlled = row.controlled, t.first_seen_at = $now
SET t.aliases = CASE WHEN coalesce(t.controlled, false) OR toLower(row.raw_label) IN coalesce(t.aliases, []) OR size(coalesce(t.aliases, [])) >= 12
                     THEN t.aliases ELSE coalesce(t.aliases, []) + toLower(row.raw_label) END
MERGE (p)-[h:HAS_TOPIC]->(t)
SET h.source = row.source, h.method = row.method, h.confidence = row.confidence, h.raw_label = row.raw_label, h.evidence = row.evidence
"""

UPSERT_REPOSITORIES = """
MATCH (inv:Investigation {id: $inv_id})
UNWIND $rows AS row
MERGE (r:Repository {github_id: row.github_id})
ON CREATE SET r.first_seen_at = $now, r.first_investigation = $inv_id
SET r += row.props, r.last_seen_at = $now
MERGE (a:Account {github_id: row.owner_id})
SET a.login = row.owner_login, a.account_type = row.owner_type, a.url = row.owner_url
MERGE (r)-[o:OWNED_BY]->(a)
SET o.source = 'github.owner'
MERGE (inv)-[d:DISCOVERED]->(r)
SET d.rank = row.rank, d.role = row.role, d.relevance = row.relevance, d.source = 'github'
"""

UPSERT_REPO_TOPICS = UPSERT_PAPER_TOPICS.replace("MATCH (p:Paper {openalex_id: row.key})", "MATCH (p:Repository {github_id: row.key})")

UPSERT_EVIDENCE_PAPER = """
UNWIND $rows AS row
MATCH (x:Paper {openalex_id: row.about_key})
MERGE (e:Evidence {id: row.id})
ON CREATE SET e.source_url = row.source_url, e.excerpt = row.excerpt, e.evidence_type = row.evidence_type,
              e.retrieved_at = row.retrieved_at, e.ref_kind = row.ref_kind, e.ref_value = row.ref_value
MERGE (e)-[:ABOUT]->(x)
"""

UPSERT_EVIDENCE_REPO = UPSERT_EVIDENCE_PAPER.replace("MATCH (x:Paper {openalex_id: row.about_key})", "MATCH (x:Repository {github_id: toInteger(row.about_key)})")

# Explicit links, driven only by evidence that literally contains the identifier.
LINK_PAPER_TO_REPO = """
MATCH (e:Evidence {evidence_type: 'explicit_reference'})-[:ABOUT]->(p:Paper)
WHERE e.ref_kind = 'github_repo'
MATCH (r:Repository {full_name_lc: e.ref_value})
MERGE (p)-[x:REFERENCES_REPOSITORY]->(r)
ON CREATE SET x.created_at = $now
SET x.source = 'openalex.record_text', x.method = 'explicit_url_match', x.confidence = 1.0,
    x.excerpt = e.excerpt, x.evidence_id = e.id
RETURN count(x) AS links
"""

LINK_REPO_TO_PAPER_ARXIV = """
MATCH (e:Evidence {evidence_type: 'explicit_reference'})-[:ABOUT]->(r:Repository)
WHERE e.ref_kind = 'arxiv'
MATCH (p:Paper {arxiv_id: e.ref_value})
MERGE (r)-[x:MENTIONS_PAPER]->(p)
ON CREATE SET x.created_at = $now
SET x.source = 'github.readme', x.method = 'explicit_identifier_match', x.confidence = 1.0,
    x.reference_kind = 'arxiv', x.reference_value = e.ref_value, x.excerpt = e.excerpt, x.evidence_id = e.id
RETURN count(x) AS links
"""

LINK_REPO_TO_PAPER_DOI = LINK_REPO_TO_PAPER_ARXIV.replace("e.ref_kind = 'arxiv'", "e.ref_kind = 'doi'") \
    .replace("(p:Paper {arxiv_id: e.ref_value})", "(p:Paper {doi: e.ref_value})") \
    .replace("x.reference_kind = 'arxiv'", "x.reference_kind = 'doi'")

LINK_CITATIONS_OUT = """
UNWIND $ids AS pid
MATCH (p:Paper {openalex_id: pid})
WHERE p.referenced_works IS NOT NULL
UNWIND p.referenced_works AS ref
MATCH (q:Paper {openalex_id: ref})
MERGE (p)-[c:CITES]->(q)
ON CREATE SET c.source = 'openalex.referenced_works', c.created_at = $now
RETURN count(c) AS links
"""

LINK_CITATIONS_IN = """
MATCH (p:Paper)
WHERE p.referenced_works IS NOT NULL AND any(ref IN p.referenced_works WHERE ref IN $ids)
UNWIND [ref IN p.referenced_works WHERE ref IN $ids] AS ref
MATCH (q:Paper {openalex_id: ref})
MERGE (p)-[c:CITES]->(q)
ON CREATE SET c.source = 'openalex.referenced_works', c.created_at = $now
RETURN count(c) AS links
"""

FINISH_INVESTIGATION = """
MATCH (i:Investigation {id: $id})
SET i.status = $status, i.completed_at = $now, i.answer_json = $answer_json, i.stats_json = $stats_json
"""


@dataclass
class IngestionReport:
    papers_written: int = 0
    repos_written: int = 0
    papers_new: int = 0
    papers_reused: int = 0
    repos_new: int = 0
    repos_reused: int = 0
    authors: int = 0
    topics_linked: int = 0
    evidence: int = 0
    explicit_links: int = 0
    citation_links: int = 0
    verified: bool = False
    verification: dict = field(default_factory=dict)


def paper_evidence(p: PaperRecord) -> list[EvidenceRecord]:
    out = []
    if p.abstract:
        out.append(EvidenceRecord.make(p.url, p.abstract[:600], "paper_abstract", about_kind="Paper", about_key=p.openalex_id))
    for ref in p.github_refs:
        out.append(EvidenceRecord.make(p.url, ref.context or f"github.com/{ref.value}", "explicit_reference",
                                       about_kind="Paper", about_key=p.openalex_id, ref_kind=ref.kind, ref_value=ref.value))
    return out


def repo_evidence(r: RepositoryRecord) -> list[EvidenceRecord]:
    out = []
    key = str(r.github_id)
    if r.description:
        out.append(EvidenceRecord.make(r.url, r.description, "repository_description", about_kind="Repository", about_key=key))
    if r.readme_excerpt:
        out.append(EvidenceRecord.make(r.url + "#readme", r.readme_excerpt, "repository_readme", about_kind="Repository", about_key=key))
    for ref in r.readme_refs:
        out.append(EvidenceRecord.make(r.url + "#readme", ref.context or ref.value, "explicit_reference",
                                       about_kind="Repository", about_key=key, ref_kind=ref.kind, ref_value=ref.value))
    return out


class GraphIngestor:
    def __init__(self, store: GraphStore) -> None:
        self.store = store

    # ------------------------------------------------------------ investigation
    def upsert_investigation(self, inv_id: str, plan: SearchPlan, status: str = "running") -> None:
        now = utc_now()
        self.store.query(UPSERT_INVESTIGATION, {
            "id": inv_id, "query": plan.question, "status": status, "main_topic": plan.main_topic,
            "plan_json": plan.model_dump_json(), "now": now,
        })
        focus = []
        for tid, name in zip(plan.focus_topics, plan.focus_topic_names):
            ct = get_controlled_topic(tid)
            focus.append({"canonical_id": tid, "name": name, "aliases": topic_aliases(tid), "generic": bool(ct and ct.generic),
                          "controlled": ct is not None})
        if focus:
            self.store.query(LINK_FOCUS_TOPICS, {"id": inv_id, "topics": focus, "now": now})

    def finish_investigation(self, inv_id: str, status: str, answer: dict | None, stats: dict | None) -> None:
        self.store.query(FINISH_INVESTIGATION, {
            "id": inv_id, "status": status, "now": utc_now(),
            "answer_json": json.dumps(answer or {}, default=str), "stats_json": json.dumps(stats or {}, default=str),
        })
        self.store.flush()

    # ----------------------------------------------------------------- memory
    def existing_keys(self, paper_ids: list[str], repo_ids: list[int]) -> tuple[set[str], set[int]]:
        papers = self.store.query("MATCH (p:Paper) WHERE p.openalex_id IN $ids RETURN p.openalex_id AS k", {"ids": paper_ids})
        repos = self.store.query("MATCH (r:Repository) WHERE r.github_id IN $ids RETURN r.github_id AS k", {"ids": repo_ids})
        return {r["k"] for r in papers}, {r["k"] for r in repos}

    # ----------------------------------------------------------------- ingest
    def ingest(self, inv_id: str, papers: list[PaperRecord], repos: list[RepositoryRecord]) -> IngestionReport:
        report = IngestionReport()
        now = utc_now()
        old_papers, old_repos = self.existing_keys([p.openalex_id for p in papers], [r.github_id for r in repos])
        report.papers_reused = len(old_papers)
        report.papers_new = len(papers) - len(old_papers)
        report.repos_reused = len(old_repos)
        report.repos_new = len(repos) - len(old_repos)

        paper_rows, authorships, affiliations, paper_topics = [], [], [], []
        for rank, p in enumerate(papers, 1):
            paper_rows.append({
                "openalex_id": p.openalex_id, "rank": rank, "role": p.role, "relevance": p.relevance,
                "props": _clean({
                    "doi": p.doi, "arxiv_id": p.arxiv_id, "title": p.title, "abstract": (p.abstract or "")[:3000] or None,
                    "publication_year": p.publication_year, "url": p.url, "cited_by_count": p.cited_by_count,
                    "venue": p.venue, "referenced_works": p.referenced_work_ids or None, "source": "openalex",
                    "retrieved_at": p.retrieved_at,
                }),
            })
            for a in p.authors:
                authorships.append({"paper_id": p.openalex_id, "author_id": a.openalex_id, "name": a.name,
                                    "orcid": a.orcid, "position": a.position})
                for inst in a.institutions:
                    affiliations.append({"author_id": a.openalex_id, "institution_id": inst.openalex_id,
                                         "name": inst.name, "country": inst.country, "paper_id": p.openalex_id})
            paper_topics += [_topic_row(p.openalex_id, t) for t in p.topics]

        repo_rows, repo_topics = [], []
        for rank, r in enumerate(repos, 1):
            repo_rows.append({
                "github_id": r.github_id, "rank": rank, "role": r.role, "relevance": r.relevance,
                "owner_id": r.owner.github_id, "owner_login": r.owner.login, "owner_type": r.owner.account_type,
                "owner_url": r.owner.url or f"https://github.com/{r.owner.login}",
                "props": _clean({
                    "full_name": r.full_name, "full_name_lc": r.full_name.lower(), "description": r.description,
                    "url": r.url, "homepage": r.homepage, "language": r.language, "stars": r.stars,
                    "updated_at": r.updated_at, "pushed_at": r.pushed_at, "github_topics": r.github_topics or None,
                    "readme_excerpt": r.readme_excerpt, "source": "github", "retrieved_at": r.retrieved_at,
                }),
            })
            repo_topics += [_topic_row(r.github_id, t) for t in r.topics]  # type: ignore[arg-type]

        # Evidence (abstract / description / README excerpts and literal references)
        p_ev = [ev for p in papers for ev in paper_evidence(p)]
        r_ev = [ev for r in repos for ev in repo_evidence(r)]

        stmts = [
            (UPSERT_PAPERS, {"inv_id": inv_id, "rows": paper_rows, "now": now}),
            (UPSERT_AUTHORSHIPS, {"rows": authorships, "now": now}),
            (UPSERT_AFFILIATIONS, {"rows": affiliations}),
            (UPSERT_PAPER_TOPICS, {"rows": paper_topics, "now": now}),
            (UPSERT_REPOSITORIES, {"inv_id": inv_id, "rows": repo_rows, "now": now}),
            (UPSERT_REPO_TOPICS, {"rows": repo_topics, "now": now}),
            (UPSERT_EVIDENCE_PAPER, {"rows": [ev.model_dump() for ev in p_ev]}),
            (UPSERT_EVIDENCE_REPO, {"rows": [ev.model_dump() for ev in r_ev]}),
        ]
        self.store.write_transaction(stmts)

        report.papers_written = len(paper_rows)
        report.repos_written = len(repo_rows)
        report.authors = len({a["author_id"] for a in authorships})
        report.topics_linked = len(paper_topics) + len(repo_topics)
        report.evidence = len(p_ev) + len(r_ev)

        report.explicit_links = self.link_explicit_references()
        report.citation_links = self.link_citations([p.openalex_id for p in papers])
        report.verification = self.verify(inv_id, papers, repos)
        report.verified = report.verification.get("ok", False)
        self.store.flush()
        return report

    def link_explicit_references(self) -> int:
        now = utc_now()
        total = 0
        for stmt in (LINK_PAPER_TO_REPO, LINK_REPO_TO_PAPER_ARXIV, LINK_REPO_TO_PAPER_DOI):
            rows = self.store.query(stmt, {"now": now})
            total += rows[0]["links"] if rows else 0
        return total

    def link_citations(self, paper_ids: list[str]) -> int:
        if not paper_ids:
            return 0
        now = utc_now()
        self.store.query(LINK_CITATIONS_OUT, {"ids": paper_ids, "now": now})
        self.store.query(LINK_CITATIONS_IN, {"ids": paper_ids, "now": now})
        rows = self.store.query(
            "MATCH (a:Paper)-[c:CITES]->(b:Paper) WHERE a.openalex_id IN $ids OR b.openalex_id IN $ids RETURN count(c) AS c",
            {"ids": paper_ids})
        return rows[0]["c"] if rows else 0

    # ----------------------------------------------------------------- verify
    def verify(self, inv_id: str, papers: list[PaperRecord], repos: list[RepositoryRecord]) -> dict:
        """Read back what must now exist (entities, DISCOVERED edges, provenance on HAS_TOPIC)."""
        pids = [p.openalex_id for p in papers]
        rids = [r.github_id for r in repos]
        found_p = self.store.query("MATCH (p:Paper) WHERE p.openalex_id IN $ids RETURN count(p) AS c", {"ids": pids})[0]["c"]
        found_r = self.store.query("MATCH (r:Repository) WHERE r.github_id IN $ids RETURN count(r) AS c", {"ids": rids})[0]["c"]
        disc = self.store.query("MATCH (:Investigation {id: $id})-[d:DISCOVERED]->() RETURN count(d) AS c", {"id": inv_id})[0]["c"]
        no_prov = self.store.query(
            "MATCH (x)-[h:HAS_TOPIC]->(:Topic) WHERE h.source IS NULL OR h.method IS NULL RETURN count(h) AS c")[0]["c"]
        ok = found_p == len(set(pids)) and found_r == len(set(rids)) and disc >= len(set(pids)) + len(set(rids)) and no_prov == 0
        return {"ok": ok, "papers_expected": len(set(pids)), "papers_found": found_p, "repos_expected": len(set(rids)),
                "repos_found": found_r, "discovered_edges": disc, "topic_edges_without_provenance": no_prov}
