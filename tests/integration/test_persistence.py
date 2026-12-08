"""Relate persistence and connection ownership: close the store, reopen it, find the same paths."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from conftest import TORTOISE, ZEP, github_items, openalex_works, readme

from bridgefinder.agents.investigator import QueryPlanner
from bridgefinder.connectors.github import enrich_with_readme, parse_repository
from bridgefinder.connectors.openalex import parse_work
from bridgefinder.graph import queries as Q
from bridgefinder.graph.connection import GraphStore, get_store
from bridgefinder.graph.ingestion import GraphIngestor
from bridgefinder.graph.schema import ensure_schema
from bridgefinder.graph.traversal import shortest_paths
from bridgefinder.reasoning.paths import explain_path, render_path

MAGMA = "W7166853577"  # cites Zep in its OpenAlex reference list


def _seed(store):
    ensure_schema(store)
    ing = GraphIngestor(store)
    ing.upsert_investigation("inv_p", QueryPlanner().plan("knowledge graph agent memory"))
    works = openalex_works()
    tortoise = enrich_with_readme(parse_repository(github_items()[TORTOISE]), readme(TORTOISE))
    report = ing.ingest("inv_p", [parse_work(works[MAGMA]), parse_work(works[ZEP])], [tortoise])
    ing.finish_investigation("inv_p", "completed", {"answer": None}, {"ok": True})
    return report, tortoise.github_id


def test_graph_and_multi_hop_path_survive_reopen(tmp_path):
    path = tmp_path / "persist.rl"
    store = GraphStore(path)
    report, tortoise_id = _seed(store)
    assert report.verified
    counts = store.counts()
    lineage = Q.run(store, Q.CITATION_TO_IMPLEMENTATION, paper_ids=[MAGMA], limit=5)
    paths = shortest_paths(store, [(MAGMA, tortoise_id)], max_hops=5)
    store.close()
    assert store.closed

    reopened = GraphStore(path)
    try:
        assert reopened.counts() == counts
        # documented 2-hop chain: MAGMA -CITES-> Zep <-MENTIONS_PAPER- tortoise
        again = Q.run(reopened, Q.CITATION_TO_IMPLEMENTATION, paper_ids=[MAGMA], limit=5)
        assert again == lineage
        assert any(r["via_id"] == ZEP and r["repo_name"].lower() == TORTOISE for r in again)
        # shortest knowledge path between the same endpoints is still found, edge by edge
        again_paths = shortest_paths(reopened, [(MAGMA, tortoise_id)], max_hops=5)
        assert len(again_paths) == 1 and len(again_paths[0]["rels"]) >= 2
        assert render_path(again_paths[0]["nodes"], again_paths[0]["rels"]) == render_path(paths[0]["nodes"], paths[0]["rels"])
        kind, _ = explain_path(again_paths[0]["nodes"], again_paths[0]["rels"])
        assert kind in {"documented", "thematic"}
        inv = Q.run(reopened, Q.LIST_INVESTIGATIONS, limit=5)
        assert [(i["id"], i["status"]) for i in inv] == [("inv_p", "completed")]
    finally:
        reopened.close()


def test_store_has_a_single_owner(tmp_path):
    path = tmp_path / "owner.rl"
    first = GraphStore(path)
    first.query("CREATE (:Probe {id: 1})")
    with pytest.raises(Exception, match="(?i)lock"):
        GraphStore(path)  # a second connection to the same store is refused, even from this process
    first.close()
    second = GraphStore(path)  # once the owner closes, the store can be reopened
    assert second.query("MATCH (n:Probe) RETURN count(n) AS c")[0]["c"] == 1
    second.close()


def test_get_store_reuses_one_connection_per_path(tmp_path):
    path = tmp_path / "shared.rl"
    a, b = get_store(path), get_store(str(path))
    try:
        assert a is b
    finally:
        a.close()
    c = get_store(path)  # a closed store is replaced, not reused
    assert c is not a
    c.close()


def test_store_is_safe_to_use_from_many_threads(tmp_path):
    store = GraphStore(tmp_path / "threads.rl")
    try:
        def work(i):
            store.query("CREATE (:Probe {id: $i})", {"i": i})
            return store.query("MATCH (n:Probe {id: $i}) RETURN n.id AS id", {"i": i})[0]["id"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            assert sorted(pool.map(work, range(40))) == list(range(40))
        assert store.query("MATCH (n:Probe) RETURN count(n) AS c")[0]["c"] == 40
    finally:
        store.close()
