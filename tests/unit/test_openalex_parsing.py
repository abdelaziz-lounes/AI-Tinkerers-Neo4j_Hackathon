"""OpenAlex record parsing against real recorded works."""

from conftest import AMEM, LOUVAIN, ZEP, openalex_works

from bridgefinder.connectors.openalex import parse_work, reconstruct_abstract, relevance_score, short_id
from bridgefinder.snapshot import trim_work


def test_reconstruct_abstract_orders_by_position():
    assert reconstruct_abstract({"graphs": [1], "Knowledge": [0], "remember.": [2]}) == "Knowledge graphs remember."
    assert reconstruct_abstract(None) is None
    assert reconstruct_abstract({}) is None


def test_short_id():
    assert short_id("https://openalex.org/W4406840428") == "W4406840428"
    assert short_id(None) is None


def test_parse_real_work_identifiers_and_metadata():
    zep = parse_work(openalex_works()[ZEP])
    assert zep is not None
    assert zep.openalex_id == ZEP
    assert zep.title.startswith("Zep: A Temporal Knowledge Graph Architecture")
    assert zep.doi == "10.48550/arxiv.2501.13956"
    assert zep.arxiv_id == "2501.13956"
    assert zep.url == "https://doi.org/10.48550/arxiv.2501.13956"
    assert zep.abstract and "Zep" in zep.abstract
    assert zep.authors and all(a.openalex_id.startswith("A") for a in zep.authors)
    assert zep.referenced_work_ids and all(r.startswith("W") for r in zep.referenced_work_ids)
    assert zep.role == "search_result"


def test_topics_carry_provenance():
    zep = parse_work(openalex_works()[ZEP])
    by_id = {t.canonical_id: t for t in zep.topics}
    # controlled-vocabulary topics, each with source + method + confidence
    assert {"temporal-knowledge-graph", "knowledge-graph", "agent-memory"} <= set(by_id)
    for t in zep.topics:
        assert t.source in {"openalex_topic", "openalex_keyword", "text_vocabulary"}
        assert t.method in {"source_label", "alias_map", "normalized_label", "vocabulary_match"}
        assert 0.0 <= t.confidence <= 1.0
        if t.method == "vocabulary_match":
            assert t.evidence_excerpt and t.raw_label.lower() in t.evidence_excerpt.lower()


def test_github_url_in_abstract_becomes_explicit_reference():
    amem = parse_work(openalex_works()[AMEM])
    values = {r.value for r in amem.github_refs}
    assert "wujiangxu/a-mem" in values
    ref = next(r for r in amem.github_refs if r.value == "wujiangxu/a-mem")
    assert ref.kind == "github_repo" and "WujiangXu/A-mem" in ref.context


def test_work_without_repo_url_has_no_github_refs():
    assert parse_work(openalex_works()[ZEP]).github_refs == []


def test_non_research_records_are_rejected():
    base = dict(openalex_works()[ZEP])
    assert parse_work({**base, "type": "paratext"}) is None
    assert parse_work({**base, "title": "Proceedings of the 2025 Workshop on Agents", "display_name": None}) is None
    assert parse_work({**base, "id": None}) is None
    assert parse_work({**base, "title": "", "display_name": ""}) is None


def test_relevance_prefers_on_topic_work():
    works = openalex_works()
    zep, louvain = parse_work(works[ZEP]), parse_work(works[LOUVAIN])
    terms, focus = ["knowledge", "graph", "agent", "memory"], {"knowledge-graph", "agent-memory"}
    assert relevance_score(zep, terms, focus) > relevance_score(louvain, terms, focus)


def test_trimming_preserves_parse_results():
    for wid, raw in list(openalex_works().items())[:15]:
        noisy = {**raw, "unused_field": {"x": 1}, "counts_by_year": [1, 2, 3]}
        a, b = parse_work(noisy), parse_work(trim_work(noisy))
        if a is None:
            assert b is None
            continue
        assert a.model_dump(exclude={"retrieved_at"}) == b.model_dump(exclude={"retrieved_at"}), wid
