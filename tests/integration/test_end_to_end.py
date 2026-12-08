"""End-to-end: two investigations replayed from recorded API responses into a temporary Relate
store - the second reuses the first's knowledge - then the store is closed and reopened."""

import pytest
from conftest import fixture_settings, manifest

from bridgefinder.graph.connection import GraphStore
from bridgefinder.orchestrator import Orchestrator, list_investigations, load_investigation


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("e2e")
    settings = fixture_settings(tmp)
    store = GraphStore(settings.db_path)
    orch = Orchestrator.from_settings(settings, store)
    q1, q2 = manifest()["questions"]
    first = orch.run(q1)
    second = orch.run(q2)
    again = orch.run(q1)
    counts = store.counts()
    yield {"settings": settings, "store": store, "first": first, "second": second, "again": again, "counts": counts}
    if not store.closed:
        store.close()


def test_replay_reproduces_the_recorded_run(run):
    m = manifest()["results"]
    for result, recorded in ((run["first"], m[0]), (run["second"], m[1])):
        assert sorted(result.bundle.paper_ids()) == recorded["papers"]
        assert sorted(result.bundle.repo_ids()) == recorded["repos"]
        assert result.ingestion.verified
        assert result.mode == "offline replay"
        assert not result.bundle.warnings


def test_answer_is_cited_and_labelled(run):
    res = run["first"]
    refs = res.pack.refs()
    assert res.answer.method == "deterministic"
    assert res.answer.findings and res.answer.limitations
    for f in res.answer.findings:
        assert f.citations and set(f.citations) <= refs
    assert res.answer.validation["findings_dropped_uncited"] == 0


def test_explicit_links_and_traversal(run):
    s = run["first"].analysis.summary()
    assert s["explicit_links"] >= 1 and s["topic_bridges"] >= 1 and s["multi_hop_paths"] >= 1
    for p in run["first"].analysis.paths:
        assert p["kind"] in {"documented", "thematic"} and len(p["rels"]) >= 2
    # every bridge explanation is honest about what a shared topic means
    assert all("does not show that the repository implements" in b.explanation for b in run["first"].analysis.bridges)


def test_second_investigation_reuses_memory(run):
    first, second = run["first"], run["second"]
    overlap_papers = set(first.bundle.paper_ids()) & set(second.bundle.paper_ids())
    overlap_repos = set(first.bundle.repo_ids()) & set(second.bundle.repo_ids())
    assert overlap_papers and overlap_repos
    assert second.ingestion.papers_reused == len(overlap_papers)
    assert second.ingestion.repos_reused == len(overlap_repos)
    assert second.recall.entities, "graph memory should surface known entities before fetching"
    assert first.id in {i["id"] for i in second.recall.investigations}
    assert first.id in {i["id"] for i in second.analysis.related_investigations}
    assert any(i.kind == "memory" for i in second.pack.items)
    assert any(f.title.startswith("Reused knowledge") for f in second.answer.findings)


def test_repeating_an_investigation_reconfirms_instead_of_duplicating(run):
    again, first = run["again"], run["first"]
    assert again.ingestion.papers_new == 0 and again.ingestion.repos_new == 0
    assert again.analysis.discovery_stats["reconfirmed"] > 0
    store = run["store"]
    dupes = store.query("MATCH (d:Discovery) WITH d.id AS id, count(*) AS n WHERE n > 1 RETURN count(id) AS c")[0]["c"]
    assert dupes == 0
    confirmed = store.query("MATCH (d:Discovery) WHERE d.times_confirmed >= 2 RETURN count(d) AS c")[0]["c"]
    assert confirmed == again.analysis.discovery_stats["reconfirmed"]
    assert first.id != again.id


def test_graph_integrity(run):
    store = run["store"]
    q = lambda c: store.query(c)[0]["c"]  # noqa: E731
    # inferences live in Discovery nodes, each tied to an investigation, with confidence below certainty for topics
    assert q("MATCH (d:Discovery) WHERE NOT EXISTS { (d)-[:FOUND_DURING]->(:Investigation) } RETURN count(d) AS c") == 0
    assert q("MATCH (d:Discovery {kind: 'topic_bridge'}) WHERE d.confidence >= 1.0 OR d.method <> 'shared_normalized_topics' "
             "RETURN count(d) AS c") == 0
    assert q("MATCH (d:Discovery {kind: 'topic_bridge'}) WHERE NOT EXISTS { (d)-[:VIA]->(:Topic) } RETURN count(d) AS c") == 0
    # every explicit link is backed by evidence that literally contains the target's identifier
    assert q("""
        MATCH (a)-[x:MENTIONS_PAPER|REFERENCES_REPOSITORY]->(b)
        OPTIONAL MATCH (e:Evidence {id: x.evidence_id})
        WITH x, b, e
        WHERE e IS NULL OR e.evidence_type <> 'explicit_reference'
           OR NOT (e.ref_value = b.arxiv_id OR e.ref_value = b.doi OR e.ref_value = b.full_name_lc)
        RETURN count(x) AS c""") == 0
    # no topic edge without provenance
    assert q("MATCH ()-[h:HAS_TOPIC]->() WHERE h.source IS NULL OR h.method IS NULL RETURN count(h) AS c") == 0


def test_all_integrity_checks_pass(run):
    from bridgefinder.graph.integrity import run_checks

    checks = run_checks(run["store"])
    assert len(checks) >= 15
    assert not [c for c in checks if not c.ok]


def test_history_survives_close_and_reopen(run):
    store, settings = run["store"], run["settings"]
    store.close()
    reopened = GraphStore(settings.db_path)
    try:
        assert reopened.counts() == run["counts"]
        history = list_investigations(reopened)
        assert len(history) == 3 and {h["status"] for h in history} == {"completed"}
        loaded = load_investigation(reopened, run["second"].id)
        assert loaded["question"] == run["second"].question
        assert len(loaded["answer"].findings) == len(run["second"].answer.findings)
        assert loaded["analysis"].paths, "multi-hop paths are recomputed from the reopened graph"
        assert loaded["analysis"].related_investigations
    finally:
        reopened.close()
