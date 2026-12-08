"""Query understanding: controlled topics + keywords -> bounded search plan."""

import pytest

from bridgefinder.agents.investigator import QueryPlanner
from bridgefinder.config import load_settings
from bridgefinder.connectors.github import GitHubClient
from bridgefinder.connectors.openalex import OpenAlexClient
from bridgefinder.llm.provider import LLMError, ProviderStatus
from bridgefinder.orchestrator import Orchestrator

DEMO = ("Investigate how knowledge graphs can improve persistent memory in AI agents. Find relevant academic research "
        "and open-source implementations, then explain the connections.")


def test_demo_question_plan():
    plan = QueryPlanner(12, 12).plan(DEMO)
    assert plan.focus_topics[:2] == ["knowledge-graph", "agent-memory"]
    assert plan.openalex_queries[0] == "knowledge graph agent memory"
    assert "topic:knowledge-graph memory" in plan.github_queries
    assert len(plan.openalex_queries) <= 2 and len(plan.github_queries) <= 2
    assert plan.max_papers == 12 and plan.max_repos == 12
    joined = " ".join(plan.openalex_queries + plan.github_queries)
    for noise in ("investigate", "explain", "then", "academic", "open-source", "implementations"):
        assert noise not in joined


def test_specific_topics_win_over_generic_ones():
    plan = QueryPlanner().plan("How are temporal knowledge graphs used for long-term memory in LLM agents?")
    assert plan.focus_topics[0] == "temporal-knowledge-graph"
    assert "llm" not in plan.focus_topics  # generic, specific topics exist
    assert plan.openalex_queries[0] == "temporal knowledge graph"


def test_text_to_cypher_question():
    plan = QueryPlanner().plan("Find research and open-source tools for text-to-Cypher question answering over graph databases.")
    assert plan.focus_topics[0] == "text-to-cypher"
    assert plan.openalex_queries[0].startswith("text to cypher")
    assert not any(t.startswith("-") or t.endswith("-") for t in plan.search_terms)


def test_question_without_known_topics_falls_back_to_keywords():
    plan = QueryPlanner().plan("quantum error correction with surface codes")
    assert plan.focus_topics == []
    assert plan.openalex_queries[0] == "quantum error correction surface"
    assert plan.github_queries


def test_plan_is_deterministic():
    assert QueryPlanner().plan(DEMO) == QueryPlanner().plan("  " + DEMO.replace(" ", "  ") + " ")


# ------------------------------------------------------------------ free-form questions
def test_question_filler_is_not_searched():
    plan = QueryPlanner().plan("What research opportunities exist at the intersection of robotics and sustainable agriculture?")
    joined = " ".join(plan.openalex_queries + plan.github_queries)
    assert "sustainable agriculture" in plan.openalex_queries[0]
    for filler in ("opportunities", "exist", "intersection"):
        assert filler not in joined


def test_acronyms_are_kept_unless_a_topic_covers_them():
    plan = QueryPlanner().plan("Can AI data centers contribute to the decarbonization of urban heating?")
    assert plan.openalex_queries[0].startswith("ai data centers")
    assert "contribute" not in " ".join(plan.openalex_queries)
    assert "urban heating" in plan.github_queries  # the target domain, not a second generic query
    # "AI agents" is a recognised topic, so the bare acronym adds nothing there
    assert QueryPlanner().plan(DEMO).openalex_queries[0] == "knowledge graph agent memory"


# ---------------------------------------------------------------- LLM-assisted planning
class StandInPlanner:
    """Test double for an LLM provider (no network, no real model): returns a fixed planner output."""

    name, model = "stand-in", "fixed-output"

    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, 0

    def complete_json(self, system, user, schema, *, max_tokens=16000):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


DATA_CENTRES = "Can AI data centers contribute to the decarbonization of urban heating?"


def test_llm_directions_and_queries_are_cleaned_and_bounded():
    raw = {"main_topic": "Data-centre waste heat for district heating",
           "research_directions": ["Data center waste heat recovery", "Heat pumps", "District heating networks",
                                   "Urban energy systems", "one too many"],
           "openalex_queries": ['"data center" waste heat AND district heating', "title:heat pumps data centres",
                                "urban heat decarbonization", "a fourth query"],
           "github_queries": ["district heating simulation", "waste heat recovery model", "third"]}
    llm = StandInPlanner(raw)
    rule = QueryPlanner().plan(DATA_CENTRES)
    plan = QueryPlanner(llm=llm).plan(DATA_CENTRES)
    assert llm.calls == 1
    assert plan.research_directions == raw["research_directions"][:4]
    assert plan.openalex_queries == ["data center waste heat district heating", "title heat pumps data centres"]
    assert plan.github_queries == ["district heating simulation", "waste heat recovery model"]
    assert plan.focus_topics == rule.focus_topics  # memory recall stays rule-based
    assert {"district", "heating", "pumps"} <= set(plan.search_terms)
    assert plan.method.startswith("LLM research directions (stand-in:fixed-output)")


@pytest.mark.parametrize("llm", [
    StandInPlanner(error=LLMError("OpenAI request failed (APITimeoutError)")),
    StandInPlanner({"openalex_queries": ["", "!!!"], "github_queries": ["x"]}),
    StandInPlanner(["not", "an", "object"]),
], ids=["provider-error", "no-usable-query", "not-an-object"])
def test_unusable_llm_plans_fall_back_to_the_rule_based_plan(llm):
    rule = QueryPlanner().plan(DATA_CENTRES)
    plan = QueryPlanner(llm=llm).plan(DATA_CENTRES)
    assert plan.openalex_queries == rule.openalex_queries and plan.github_queries == rule.github_queries
    assert plan.research_directions == []
    assert "LLM planning (stand-in:fixed-output) unavailable" in plan.method


def test_offline_replay_never_plans_with_the_llm(store, tmp_path):
    def orchestrator(offline):
        settings = load_settings(offline=offline, db_path=tmp_path / "x.rl", llm_provider="none")
        return Orchestrator(store, settings, openalex=OpenAlexClient(tmp_path, offline=True),
                            github=GitHubClient(tmp_path, offline=True),
                            provider_status=ProviderStatus(StandInPlanner({}), "stand-in", ""))
    assert orchestrator(offline=True).planner.llm is None
    assert orchestrator(offline=False).planner.llm is not None
