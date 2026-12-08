"""Ingestion into a real (temporary) Relate store: provenance, idempotency, explicit-link integrity."""

import pytest
from conftest import AMEM, COGNEE, TORTOISE, ZEP, github_items, openalex_works, readme

from bridgefinder.agents.investigator import QueryPlanner
from bridgefinder.connectors.github import enrich_with_readme, parse_repository
from bridgefinder.connectors.openalex import parse_work
from bridgefinder.graph.ingestion import GraphIngestor

KNOWLEDGE = ("Paper", "Repository", "Topic", "Author", "Institution", "Account", "Evidence")


def paper(wid, role="search_result"):
    return parse_work(openalex_works()[wid], role=role)


def repo(name, role="search_result", with_readme=True):
    r = parse_repository(github_items()[name], role=role)
    return enrich_with_readme(r, readme(name)) if with_readme else r


def start(store, inv_id="inv_1", question="How do knowledge graphs give AI agents persistent memory?"):
    ing = GraphIngestor(store)
    ing.upsert_investigation(inv_id, QueryPlanner().plan(question))
    return ing


def one(store, cypher, **params):
    rows = store.query(cypher, params)
    return rows[0] if rows else None


def test_ingest_writes_verified_entities_with_provenance(store):
    ing = start(store)
    report = ing.ingest("inv_1", [paper(ZEP), paper(AMEM)], [repo(TORTOISE), repo(COGNEE), repo("wujiangxu/a-mem")])
    assert report.verified, report.verification
    assert (report.papers_new, report.repos_new, report.papers_reused) == (2, 3, 0)
    assert report.authors > 0 and report.evidence > 0 and report.topics_linked > 0

    assert one(store, "MATCH (p:Paper {openalex_id: $id}) RETURN p.title AS t, p.source AS s, p.retrieved_at AS r",
               id=ZEP)["s"] == "openalex"
    # every knowledge relationship carries its source
    missing = one(store, "MATCH ()-[r:HAS_TOPIC|AUTHORED_BY|AFFILIATED_WITH|OWNED_BY|CITES|REFERENCES_REPOSITORY|MENTIONS_PAPER]->() "
                         "WHERE r.source IS NULL RETURN count(r) AS c")["c"]
    assert missing == 0
    topic_edges = store.query("MATCH ()-[h:HAS_TOPIC]->() RETURN h.method AS m, h.confidence AS c")
    assert topic_edges and all(r["m"] and 0 <= r["c"] <= 1 for r in topic_edges)
    assert one(store, "MATCH (:Investigation {id: 'inv_1'})-[d:DISCOVERED]->() RETURN count(d) AS c")["c"] == 5


def test_explicit_links_come_only_from_literal_identifiers(store):
    ing = start(store)
    ing.ingest("inv_1", [paper(ZEP), paper(AMEM)], [repo(TORTOISE), repo(COGNEE), repo("wujiangxu/a-mem")])
    links = store.query(
        "MATCH (a)-[x:MENTIONS_PAPER|REFERENCES_REPOSITORY]->(b) "
        "RETURN type(x) AS t, coalesce(a.openalex_id, a.full_name_lc) AS a, coalesce(b.openalex_id, b.full_name_lc) AS b, "
        "x.method AS method, x.confidence AS conf, x.evidence_id AS ev")
    pairs = {(l["t"], l["a"], l["b"]) for l in links}
    assert ("MENTIONS_PAPER", TORTOISE, ZEP) in pairs                # README cites arXiv 2501.13956
    assert ("REFERENCES_REPOSITORY", AMEM, "wujiangxu/a-mem") in pairs  # abstract links github.com/WujiangXu/A-mem
    for l in links:
        assert l["method"] in {"explicit_identifier_match", "explicit_url_match"} and l["conf"] == 1.0
        ev = one(store, "MATCH (e:Evidence {id: $id}) RETURN e.excerpt AS x, e.ref_value AS v, e.evidence_type AS t", id=l["ev"])
        assert ev["t"] == "explicit_reference" and ev["v"].lower() in ev["x"].lower()


def test_shared_topics_never_become_explicit_links(store):
    ing = start(store)
    prose_only = enrich_with_readme(repo(COGNEE, with_readme=False),
                                    "Inspired by Zep's temporal knowledge graph architecture for agent memory.")
    assert prose_only.readme_refs == []
    ing.ingest("inv_1", [paper(ZEP)], [prose_only])
    zep_id, cognee_id = ZEP, github_items()[COGNEE]["id"]
    shared = one(store, "MATCH (:Paper {openalex_id: $p})-[:HAS_TOPIC]->(t:Topic)<-[:HAS_TOPIC]-(:Repository {github_id: $r}) "
                        "RETURN count(t) AS c", p=zep_id, r=cognee_id)["c"]
    assert shared >= 2  # they clearly overlap thematically...
    direct = one(store, "MATCH (:Paper {openalex_id: $p})-[x]-(:Repository {github_id: $r}) RETURN count(x) AS c",
                 p=zep_id, r=cognee_id)["c"]
    assert direct == 0  # ...but no factual edge is invented from that overlap


def test_reingest_is_idempotent(store):
    ing = start(store)
    papers, repos = [paper(ZEP), paper(AMEM)], [repo(TORTOISE), repo(COGNEE)]
    ing.ingest("inv_1", papers, repos)
    before = store.counts()
    ing.ingest("inv_1", papers, repos)
    assert store.counts() == before

    ing.upsert_investigation("inv_2", QueryPlanner().plan("temporal knowledge graphs for agent memory"))
    report = ing.ingest("inv_2", papers, repos)
    after = store.counts()
    assert (report.papers_reused, report.papers_new, report.repos_reused, report.repos_new) == (2, 0, 2, 0)
    for label in KNOWLEDGE:
        assert after["nodes"].get(label) == before["nodes"].get(label), label
    for rel in ("HAS_TOPIC", "AUTHORED_BY", "OWNED_BY", "MENTIONS_PAPER", "REFERENCES_REPOSITORY", "CITES"):
        assert after["relationships"].get(rel) == before["relationships"].get(rel), rel
    assert after["nodes"]["Investigation"] == 2


def test_links_form_across_investigations(store):
    ing = start(store)
    ing.ingest("inv_1", [], [repo(TORTOISE)])  # README citing Zep arrives first...
    assert one(store, "MATCH ()-[x:MENTIONS_PAPER]->() RETURN count(x) AS c")["c"] == 0
    ing.upsert_investigation("inv_2", QueryPlanner().plan("temporal knowledge graph agent memory"))
    report = ing.ingest("inv_2", [paper(ZEP)], [])  # ...the paper arrives in a later investigation
    assert report.explicit_links >= 1
    assert one(store, "MATCH (r:Repository)-[:MENTIONS_PAPER]->(p:Paper {openalex_id: $p}) RETURN r.full_name_lc AS r",
               p=ZEP)["r"] == TORTOISE


def test_citations_are_linked_from_reference_lists(store):
    works = openalex_works()
    zep = paper(ZEP)
    cited = [w for w in zep.referenced_work_ids if w in works][:4]
    assert cited
    ing = start(store)
    batch = [zep] + [paper(w, role="cited_reference") for w in cited]
    report = ing.ingest("inv_1", batch, [])
    rows = store.query("MATCH (:Paper {openalex_id: $p})-[c:CITES]->(q:Paper) RETURN q.openalex_id AS q, c.source AS s", {"p": ZEP})
    assert {r["q"] for r in rows} == set(cited) and {r["s"] for r in rows} == {"openalex.referenced_works"}
    # every CITES edge (including citations among the cited papers) is backed by the citing paper's reference list
    refs = {p.openalex_id: set(p.referenced_work_ids) for p in batch}
    edges = store.query("MATCH (a:Paper)-[:CITES]->(b:Paper) RETURN a.openalex_id AS a, b.openalex_id AS b")
    assert edges and all(e["b"] in refs[e["a"]] for e in edges)
    expected = sum(1 for a in refs for b in refs if b in refs[a])
    assert report.citation_links == len(edges) == expected


def test_failed_transaction_rolls_back(store):
    with pytest.raises(Exception):
        store.write_transaction([("CREATE (:Probe {id: 1})", None), ("THIS IS NOT CYPHER", None)])
    assert one(store, "MATCH (n:Probe) RETURN count(n) AS c")["c"] == 0
    store.write_transaction([("CREATE (:Probe {id: 2})", None)])
    assert one(store, "MATCH (n:Probe) RETURN count(n) AS c")["c"] == 1
