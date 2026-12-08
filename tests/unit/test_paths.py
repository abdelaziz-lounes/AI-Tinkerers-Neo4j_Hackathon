"""Connection scoring and honest explanations (a shared topic is never 'implementation')."""

import pytest

from bridgefinder.reasoning.paths import explain_path, path_confidence, rank_bridges, render_path, score_bridge, topic_weight


def _row(*topics):
    return {"paper_id": "W1", "paper_title": "Zep", "repo_id": 7, "repo_name": "getzep/graphiti", "shared": list(topics)}


def _t(name, generic=False, degree=3, conf=0.8):
    return {"id": name.lower(), "name": name, "generic": generic, "degree": degree, "paper_conf": conf, "repo_conf": conf}


def test_topic_weight_penalizes_generic_and_common_topics():
    assert topic_weight(_t("LLM", generic=True)) == pytest.approx(topic_weight(_t("KG")) * 0.25)
    assert topic_weight(_t("KG", degree=50)) < topic_weight(_t("KG", degree=3))


def test_single_generic_topic_is_weak():
    assert score_bridge(_row(_t("Large Language Models", generic=True))).strength == "weak"


def test_strength_levels():
    strong = score_bridge(_row(_t("Knowledge Graphs"), _t("Agent Memory"), _t("Temporal Knowledge Graphs"), _t("RAG")))
    assert strong.strength == "strong" and strong.score >= 0.8
    moderate = score_bridge(_row(_t("Knowledge Graphs"), _t("Agent Memory")))
    assert moderate.strength == "moderate"


def test_bridge_explanation_never_claims_implementation():
    b = score_bridge(_row(_t("Knowledge Graphs"), _t("Agent Memory"), _t("LLM", generic=True)))
    assert "thematic overlap" in b.explanation
    assert "does not show that the repository implements the paper" in b.explanation
    assert b.specific_topics == ["Knowledge Graphs", "Agent Memory"] and b.generic_topics == ["LLM"]


def test_rank_bridges_drops_weak_by_default():
    rows = [_row(_t("LLM", generic=True)), _row(_t("Knowledge Graphs"), _t("Agent Memory"))]
    assert [b.strength for b in rank_bridges(rows)] == ["moderate"]
    assert len(rank_bridges(rows, include_weak=True)) == 2


NODES = [
    {"id": "p1", "label": "Paper", "name": "MAGMA"},
    {"id": "p2", "label": "Paper", "name": "Zep"},
    {"id": "r1", "label": "Repository", "name": "daniel-ospina/tortoise"},
]


def test_documented_path_keeps_direction():
    rels = [{"type": "CITES", "start": "p1", "end": "p2"}, {"type": "MENTIONS_PAPER", "start": "r1", "end": "p2"}]
    assert render_path(NODES, rels) == ("Paper: MAGMA -[CITES]-> Paper: Zep <-[MENTIONS_PAPER]- "
                                        "Repository: daniel-ospina/tortoise")
    kind, text = explain_path(NODES, rels)
    assert kind == "documented"
    assert "'MAGMA' cites 'Zep'" in text and "README of 'daniel-ospina/tortoise' explicitly references 'Zep'" in text
    assert path_confidence(rels) == pytest.approx(0.81)


def test_topic_hop_makes_path_thematic():
    nodes = [NODES[0], {"id": "t1", "label": "Topic", "name": "Agent Memory"}, NODES[2]]
    rels = [{"type": "HAS_TOPIC", "start": "p1", "end": "t1"}, {"type": "HAS_TOPIC", "start": "r1", "end": "t1"}]
    kind, text = explain_path(nodes, rels)
    assert kind == "thematic" and "thematic connection" in text
    assert path_confidence(rels) == pytest.approx(0.36)
