"""Entity / topic normalization: controlled alias map, stop labels, literal text matching."""

import pytest

from bridgefinder.extraction.entities import TopicMention
from bridgefinder.extraction.normalization import (
    ALIAS_INDEX,
    CONTROLLED_TOPICS,
    detect_topics_in_text,
    extract_keywords,
    merge_topics,
    normalize_label,
    normalize_topic_label,
    singularize,
    slugify,
)


@pytest.mark.parametrize("raw,source,expected_id,method", [
    ("Knowledge Graphs", "openalex_topic", "knowledge-graph", "source_label"),
    ("knowledge-graph", "github_topic", "knowledge-graph", "source_label"),
    ("agentic memory", "openalex_keyword", "agent-memory", "alias_map"),
    ("long-term-memory", "github_topic", "agent-memory", "alias_map"),
    ("GraphRAG", "github_topic", "graph-rag", "source_label"),
    ("graph-rag", "github_topic", "graph-rag", "source_label"),
    ("Neo4j", "github_topic", "graph-database", "alias_map"),
    ("text2cypher", "github_topic", "text-to-cypher", "alias_map"),
    ("RAG", "github_topic", "rag", "source_label"),
])
def test_labels_map_to_controlled_topics(raw, source, expected_id, method):
    t = normalize_topic_label(raw, source)
    assert t is not None and t.canonical_id == expected_id and t.method == method and t.source == source


@pytest.mark.parametrize("raw", ["Computer science", "python", "hacktoberfest", "Memory", "Graph", "a"])
def test_stop_labels_never_become_topics(raw):
    assert normalize_topic_label(raw, "openalex_keyword") is None


def test_unmapped_label_is_normalized_not_guessed():
    t = normalize_topic_label("Scene Graphs", "openalex_keyword", 0.42)
    assert t.canonical_id == "scene-graph" and t.method == "normalized_label" and t.confidence == 0.42
    assert normalize_topic_label("a very long label that has far too many words to be a topic", "github_topic") is None


def test_generic_topics_are_flagged():
    assert normalize_topic_label("LLMs", "github_topic").generic is True
    assert normalize_topic_label("knowledge graph", "github_topic").generic is False


def test_confidence_defaults_by_source():
    assert normalize_topic_label("knowledge-graph", "github_topic").confidence == 0.9
    assert normalize_topic_label("Knowledge Graphs", "openalex_topic").confidence == 0.6
    assert normalize_topic_label("Knowledge Graphs", "openalex_topic", 0.97).confidence == 0.97


def test_alias_index_is_collision_free_and_complete():
    for topic in CONTROLLED_TOPICS:
        assert ALIAS_INDEX[normalize_label(topic.name)].id == topic.id
        for alias in topic.aliases:
            assert ALIAS_INDEX[normalize_label(alias)].id == topic.id


def test_singularize_and_slugify():
    assert singularize("knowledge graphs") == "knowledge graph"
    assert singularize("agent memories") == "agent memory"
    assert singularize("graph analysis") == "graph analysis"
    assert singularize("llms") == "llms"
    assert slugify("Text-to-Cypher / QA") == "text-to-cypher-qa"


def test_text_matching_is_literal_with_excerpt_and_confidence():
    found = {t.canonical_id: t for t in detect_topics_in_text(
        "We store conversational memory in a temporal knowledge graph using Neo4j.", title="Agent memory with graphs")}
    assert found["agent-memory"].confidence == 0.8                      # title match
    assert found["temporal-knowledge-graph"].confidence == 0.65         # body match
    assert found["graph-database"].raw_label.lower() == "neo4j"
    assert "temporal knowledge graph" in found["temporal-knowledge-graph"].evidence_excerpt
    assert all(t.method == "vocabulary_match" and t.source == "text_vocabulary" for t in found.values())


def test_acronyms_are_case_sensitive_and_whole_word():
    assert "rag" in {t.canonical_id for t in detect_topics_in_text("A RAG pipeline")}
    assert "rag" not in {t.canonical_id for t in detect_topics_in_text("we drag and drop files; storage is fragile")}
    assert "knowledge-graph" in {t.canonical_id for t in detect_topics_in_text("Building KGs from text")}


def test_generic_topics_are_penalized_and_ranked_last():
    topics = detect_topics_in_text("Large language models and knowledge graphs")
    assert topics[-1].canonical_id == "llm" and topics[-1].generic
    assert topics[-1].confidence == pytest.approx(0.5)


def test_label_only_terms_do_not_match_free_text():
    # "cypher" is only accepted as an explicit label (too ambiguous in prose)
    assert "cypher" not in {t.canonical_id for t in detect_topics_in_text("The cypher was hard to crack")}
    assert normalize_topic_label("cypher", "github_topic").canonical_id == "cypher"


def test_merge_keeps_best_mention_and_excerpt():
    text = TopicMention(canonical_id="rag", name="RAG", raw_label="RAG", source="text_vocabulary",
                        method="vocabulary_match", confidence=0.65, evidence_excerpt="...a RAG pipeline...")
    label = TopicMention(canonical_id="rag", name="RAG", raw_label="rag", source="github_topic",
                         method="alias_map", confidence=0.9)
    merged = merge_topics([text], [label])
    assert len(merged) == 1 and merged[0].source == "github_topic"
    assert merged[0].evidence_excerpt == "...a RAG pipeline..."


def test_keyword_extraction_drops_instructions():
    kw = extract_keywords("Investigate how knowledge graphs can improve persistent memory in AI agents. Find relevant "
                          "academic research and open-source implementations, then explain the connections.")
    assert "persistent" in kw and "memory" in kw
    for noise in ("investigate", "find", "explain", "then", "connections", "academic", "research", "open-source"):
        assert noise not in kw


def test_keyword_extraction_keeps_hyphenated_terms_whole():
    kw = extract_keywords("Find open-source tools for text-to-Cypher question answering over long-term memory")
    assert "cypher" in kw and "long-term" in kw
    assert not any(w.startswith("-") or w.endswith("-") for w in kw)
    assert "tools" not in kw and "over" not in kw
