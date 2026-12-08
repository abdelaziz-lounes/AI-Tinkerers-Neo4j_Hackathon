"""Explicit, tested Cypher used by the graph analyst.

Every query is parameterized and bounded (LIMIT and/or fixed hop counts). Paper / repository
scopes are passed in as id lists, but the *other* side of each pattern ranges over the whole
persistent graph - that is how knowledge from earlier investigations is reused.
"""

from __future__ import annotations

from .connection import GraphStore
from .schema import FACTUAL_RELS, KNOWLEDGE_RELS

# --------------------------------------------------------------------------- memory recall
PRIOR_ENTITIES_FOR_TOPICS = """
MATCH (t:Topic) WHERE t.canonical_id IN $topic_ids
MATCH (t)<-[h:HAS_TOPIC]-(x)
WHERE (x:Paper OR x:Repository)
WITH x, collect(DISTINCT t.name) AS topics, max(h.confidence) AS conf
RETURN CASE WHEN x:Paper THEN 'Paper' ELSE 'Repository' END AS kind,
       coalesce(x.openalex_id, toString(x.github_id)) AS key,
       coalesce(x.title, x.full_name) AS name, x.url AS url, topics, size(topics) AS matched, conf,
       x.first_investigation AS first_investigation
ORDER BY matched DESC, conf DESC
LIMIT $limit
"""

PRIOR_INVESTIGATIONS_FOR_TOPICS = """
MATCH (i:Investigation)-[:FOCUSED_ON]->(t:Topic)
WHERE t.canonical_id IN $topic_ids AND i.id <> $exclude AND i.status = 'completed'
WITH i, collect(DISTINCT t.name) AS shared_topics
RETURN i.id AS id, i.query AS query, i.created_at AS created_at, shared_topics, size(shared_topics) AS overlap
ORDER BY overlap DESC, created_at DESC
LIMIT $limit
"""

# --------------------------------------------------------------------- related investigations
RELATED_INVESTIGATIONS = """
MATCH (cur:Investigation {id: $inv_id})-[:DISCOVERED]->(x)<-[:DISCOVERED]-(prev:Investigation)
WHERE prev.id <> cur.id
WITH prev, count(DISTINCT x) AS shared_entities, collect(DISTINCT coalesce(x.title, x.full_name))[..4] AS examples
OPTIONAL MATCH (prev)-[:FOCUSED_ON]->(t:Topic)<-[:FOCUSED_ON]-(:Investigation {id: $inv_id})
WITH prev, shared_entities, examples, collect(DISTINCT t.name) AS shared_topics
RETURN prev.id AS id, prev.query AS query, prev.created_at AS created_at, shared_entities, examples, shared_topics
ORDER BY shared_entities DESC
LIMIT $limit
"""

# ----------------------------------------------------------- research-to-reality: topic bridges
TOPIC_BRIDGES = """
MATCH (p:Paper)-[hp:HAS_TOPIC]->(t:Topic)<-[hr:HAS_TOPIC]-(r:Repository)
WHERE (p.openalex_id IN $paper_ids OR r.github_id IN $repo_ids)
WITH p, r, t, hp, hr, COUNT { (t)<-[:HAS_TOPIC]-() } AS degree
WITH p, r, collect({id: t.canonical_id, name: t.name, generic: coalesce(t.generic, false), degree: degree,
                    paper_method: hp.method, repo_method: hr.method,
                    paper_conf: hp.confidence, repo_conf: hr.confidence,
                    paper_evidence: hp.evidence, repo_evidence: hr.evidence}) AS shared
RETURN p.openalex_id AS paper_id, p.title AS paper_title, p.url AS paper_url, p.publication_year AS year,
       r.github_id AS repo_id, r.full_name AS repo_name, r.url AS repo_url, r.stars AS stars, shared
LIMIT $limit
"""

# --------------------------------------------------------------- explicit cross-references
EXPLICIT_LINKS = """
CALL {
  MATCH (p:Paper)-[x:REFERENCES_REPOSITORY]->(r:Repository)
  WHERE p.openalex_id IN $paper_ids OR r.github_id IN $repo_ids
  RETURN p, r, x, 'REFERENCES_REPOSITORY' AS rel
  UNION
  MATCH (r:Repository)-[x:MENTIONS_PAPER]->(p:Paper)
  WHERE p.openalex_id IN $paper_ids OR r.github_id IN $repo_ids
  RETURN p, r, x, 'MENTIONS_PAPER' AS rel
}
RETURN p.openalex_id AS paper_id, p.title AS paper_title, p.url AS paper_url,
       r.github_id AS repo_id, r.full_name AS repo_name, r.url AS repo_url, r.stars AS stars,
       rel, x.method AS method, x.excerpt AS excerpt, x.evidence_id AS evidence_id,
       x.reference_kind AS reference_kind, x.reference_value AS reference_value
LIMIT $limit
"""

# ------------------------------------------------------------------ citation structure
DIRECT_CITATIONS = """
MATCH (a:Paper)-[:CITES]->(b:Paper)
WHERE a.openalex_id IN $paper_ids AND b.openalex_id IN $paper_ids
RETURN a.openalex_id AS citing_id, a.title AS citing_title, b.openalex_id AS cited_id, b.title AS cited_title
LIMIT $limit
"""

FOUNDATIONAL_PAPERS = """
MATCH (a:Paper)-[:CITES]->(c:Paper)
WHERE a.openalex_id IN $paper_ids
WITH c, collect(DISTINCT a.title) AS citing, count(DISTINCT a) AS n
WHERE n >= 2
RETURN c.openalex_id AS id, c.title AS title, c.url AS url, c.publication_year AS year, n AS cited_by_in_scope, citing[..5] AS citing
ORDER BY n DESC
LIMIT $limit
"""

CO_CITATION_PAIRS = """
MATCH (a:Paper)-[:CITES]->(c:Paper)<-[:CITES]-(b:Paper)
WHERE a.openalex_id IN $paper_ids AND b.openalex_id IN $paper_ids AND a.openalex_id < b.openalex_id
WITH a, b, collect(DISTINCT c.title) AS shared_refs
RETURN a.openalex_id AS a_id, a.title AS a_title, b.openalex_id AS b_id, b.title AS b_title,
       size(shared_refs) AS n_shared, shared_refs[..4] AS shared_refs
ORDER BY n_shared DESC
LIMIT $limit
"""

# Multi-hop (3 hops): a paper in scope builds on (CITES) a paper that a repository README
# explicitly references - the repository is connected to the research lineage, not proven
# to implement the citing paper.
CITATION_TO_IMPLEMENTATION = """
MATCH (a:Paper)-[:CITES]->(c:Paper)<-[m:MENTIONS_PAPER]-(r:Repository)
WHERE a.openalex_id IN $paper_ids
RETURN a.openalex_id AS paper_id, a.title AS paper_title, c.openalex_id AS via_id, c.title AS via_title,
       r.github_id AS repo_id, r.full_name AS repo_name, r.url AS repo_url, r.stars AS stars,
       m.excerpt AS excerpt, m.evidence_id AS evidence_id
LIMIT $limit
"""

# ------------------------------------------------------------------ researchers
SHARED_AUTHORS = """
MATCH (au:Author)<-[:AUTHORED_BY]-(p:Paper)
WHERE p.openalex_id IN $paper_ids
WITH au, collect(DISTINCT p.title) AS in_scope
OPTIONAL MATCH (au)<-[:AUTHORED_BY]-(q:Paper) WHERE NOT q.openalex_id IN $paper_ids
WITH au, in_scope, collect(DISTINCT q.title) AS elsewhere
WHERE size(in_scope) >= 2 OR size(elsewhere) >= 1
OPTIONAL MATCH (au)-[:AFFILIATED_WITH]->(i:Institution)
RETURN au.openalex_id AS id, au.name AS name, au.orcid AS orcid, in_scope[..5] AS papers_in_scope,
       elsewhere[..5] AS papers_elsewhere, collect(DISTINCT i.name)[..3] AS institutions,
       size(in_scope) + size(elsewhere) AS total
ORDER BY total DESC
LIMIT $limit
"""

TOP_INSTITUTIONS = """
MATCH (p:Paper)-[:AUTHORED_BY]->(:Author)-[:AFFILIATED_WITH]->(i:Institution)
WHERE p.openalex_id IN $paper_ids
WITH i, count(DISTINCT p) AS papers
WHERE papers >= 2
RETURN i.openalex_id AS id, i.name AS name, i.country AS country, papers
ORDER BY papers DESC
LIMIT $limit
"""

# ------------------------------------------------------------------ shortest paths
SHORTEST_PATH = f"""
MATCH (a:Paper {{openalex_id: $paper_id}}), (b:Repository {{github_id: $repo_id}})
MATCH p = shortestPath((a)-[:$rel_types*..$max_hops]-(b))
WHERE all(n IN nodes(p) WHERE NOT (n:Topic AND coalesce(n.generic, false)))
RETURN [n IN nodes(p) | {{id: elementId(n), label: labels(n)[0],
         key: coalesce(n.openalex_id, n.canonical_id, toString(n.github_id)),
         name: coalesce(n.title, n.full_name, n.name, n.login), url: n.url}}] AS nodes,
       [r IN relationships(p) | {{type: type(r), start: elementId(startNode(r)), end: elementId(endNode(r)),
         method: r.method, source: r.source}}] AS rels
"""


def shortest_path_query(max_hops: int, rel_types: str = KNOWLEDGE_RELS) -> str:
    """Variable-length bounds and relationship types cannot be parameters in Cypher; inline a
    validated integer and one of the two known relationship-type sets."""
    hops = int(max_hops)
    if not 1 <= hops <= 6:
        raise ValueError("max_hops must be between 1 and 6")
    if rel_types not in (KNOWLEDGE_RELS, FACTUAL_RELS):
        raise ValueError("unknown relationship-type set")
    return SHORTEST_PATH.replace("$max_hops", str(hops)).replace("$rel_types", rel_types)


# ------------------------------------------------------------------ history
LIST_INVESTIGATIONS = """
MATCH (i:Investigation)
OPTIONAL MATCH (i)-[:DISCOVERED]->(x)
WITH i, count(x) AS entities, count(CASE WHEN x:Paper THEN 1 END) AS papers, count(CASE WHEN x:Repository THEN 1 END) AS repos
OPTIONAL MATCH (d:Discovery)-[:FOUND_DURING]->(i)
RETURN i.id AS id, i.query AS query, i.status AS status, i.created_at AS created_at, i.stats_json AS stats_json,
       entities, papers, repos, count(d) AS discoveries
ORDER BY created_at DESC
LIMIT $limit
"""

INVESTIGATION_RECORD = """
MATCH (i:Investigation {id: $id})
RETURN i.id AS id, i.query AS query, i.status AS status, i.created_at AS created_at,
       i.plan_json AS plan_json, i.answer_json AS answer_json, i.stats_json AS stats_json
"""

INVESTIGATION_SCOPE = """
MATCH (i:Investigation {id: $id})-[d:DISCOVERED]->(x)
RETURN CASE WHEN x:Paper THEN 'Paper' ELSE 'Repository' END AS kind,
       coalesce(x.openalex_id, toString(x.github_id)) AS key, d.rank AS rank, d.role AS role
ORDER BY kind, rank
LIMIT 200
"""


SCOPE_PAPERS = """
MATCH (i:Investigation {id: $id})-[d:DISCOVERED]->(p:Paper)
OPTIONAL MATCH (p)-[:AUTHORED_BY]->(a:Author)
WITH p, d, collect(a.name)[..4] AS authors
OPTIONAL MATCH (p)-[:HAS_TOPIC]->(t:Topic) WHERE NOT coalesce(t.generic, false)
WITH p, d, authors, collect(DISTINCT t.name)[..6] AS topics
RETURN p.openalex_id AS id, p.title AS title, p.url AS url, p.publication_year AS year, p.cited_by_count AS cited_by,
       p.venue AS venue, p.abstract AS abstract, d.role AS role, d.rank AS rank, d.relevance AS relevance,
       p.first_investigation AS first_investigation, authors, topics
ORDER BY d.role DESC, d.rank
LIMIT 80
"""

SCOPE_REPOS = """
MATCH (i:Investigation {id: $id})-[d:DISCOVERED]->(r:Repository)
OPTIONAL MATCH (r)-[:HAS_TOPIC]->(t:Topic) WHERE NOT coalesce(t.generic, false)
WITH r, d, collect(DISTINCT t.name)[..6] AS topics
RETURN r.github_id AS id, r.full_name AS name, r.url AS url, r.stars AS stars, r.language AS language,
       r.updated_at AS updated_at, r.pushed_at AS pushed_at, r.description AS description,
       r.readme_excerpt AS readme_excerpt, d.role AS role, d.rank AS rank, d.relevance AS relevance,
       r.first_investigation AS first_investigation, topics
ORDER BY d.role DESC, d.rank
LIMIT 80
"""


def run(store: GraphStore, cypher: str, **params) -> list[dict]:
    return store.query(cypher, params)
