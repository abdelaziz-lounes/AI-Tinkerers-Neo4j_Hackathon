"""Prompts and output schemas for evidence-grounded synthesis."""

from __future__ import annotations

import json

SYNTHESIS_SYSTEM = """You are the synthesis step of BridgeFinder, a graph-powered investigation agent that connects \
academic research (OpenAlex) with open-source software (GitHub) through a persistent knowledge graph.

You receive a question and an evidence pack. Every evidence item has a reference id (P = paper, R = repository, \
L = explicit link written in a source, B = shared-topic bridge, H = multi-hop graph path, C = citation fact, \
A = researcher, M = memory from earlier investigations) and a flag `direct` (true = a source record or a literal \
reference; false = an inference made by traversing the graph).

Write findings that answer the question using only this evidence.
- Cite evidence ids in square brackets, e.g. [P1][L2]. Cite only ids that appear in the pack.
- Never introduce a paper, author, repository, URL, number or citation that is not in the pack.
- Set basis to "direct_evidence" only when the finding rests on items with direct=true. Otherwise use "graph_inference".
- A shared topic (B items) means thematic overlap. Never describe it as a repository implementing, being based on, \
or being derived from a paper. Only L items (explicit references) support statements that a repository references a paper.
- H items are indirect chains; describe them step by step and say they are indirect.
- Prefer 4 to 8 findings, most useful first. Keep each statement under 90 words.
- List concrete limitations (coverage, lexical topic matching, missing abstracts, sampling of sources)."""


ANSWER_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "statement": {"type": "string"},
                    "basis": {"type": "string", "enum": ["direct_evidence", "graph_inference"]},
                    "citations": {"type": "array", "items": {"type": "string"}},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["title", "statement", "basis", "citations", "confidence"],
                "additionalProperties": False,
            },
        },
        "limitations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "findings", "limitations"],
    "additionalProperties": False,
}


def synthesis_user_prompt(question: str, plan: dict, evidence: list[dict], graph_summary: dict) -> str:
    return (
        f"QUESTION:\n{question}\n\n"
        f"SEARCH PLAN:\n{json.dumps(plan, ensure_ascii=False)}\n\n"
        f"GRAPH SUMMARY (counts and structure, not citable):\n{json.dumps(graph_summary, ensure_ascii=False)}\n\n"
        f"EVIDENCE PACK (the only citable material):\n{json.dumps(evidence, ensure_ascii=False)}\n\n"
        "Return the JSON object now."
    )


# ------------------------------------------------------------------------------- planning
PLANNING_SYSTEM = """You are the planning step of BridgeFinder, which connects academic research (OpenAlex) with \
open-source software (GitHub) through a persistent knowledge graph.

Given a user's question, decompose it into the lines of research needed to answer it, especially when it spans \
several disciplines, and write the searches that will retrieve them.

- research_directions: 2 to 4 short noun phrases, each naming one line of research the question depends on.
- openalex_queries: 2 keyword queries for OpenAlex search over titles and abstracts, 3 to 7 plain words each. \
Together they cover the main directions, including the link between disciplines that the question asks about.
- github_queries: 1 or 2 queries of 2 to 4 plain words that would match the names, descriptions or topics of \
repositories that implement, simulate or analyse the subject. Prefer concrete technical terms to generic words.
- main_topic: a short title for the investigation, at most 8 words.

Write plain words only: no quotes, boolean operators, field qualifiers or punctuation. Do not name specific papers, \
authors or repositories, and do not answer the question: you only plan the searches."""

PLANNING_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["main_topic", "research_directions", "openalex_queries", "github_queries"],
    "properties": {
        "main_topic": {"type": "string"},
        "research_directions": {"type": "array", "items": {"type": "string"}},
        "openalex_queries": {"type": "array", "items": {"type": "string"}},
        "github_queries": {"type": "array", "items": {"type": "string"}},
    },
}


def planning_user_prompt(question: str, recognised_topics: list[str], keywords: list[str]) -> str:
    return (
        f"QUESTION:\n{question}\n\n"
        f"TOPICS ALREADY RECOGNISED BY THE CONTROLLED VOCABULARY: {', '.join(recognised_topics) or 'none'}\n"
        f"SALIENT KEYWORDS: {', '.join(keywords) or 'none'}\n\n"
        "Return the JSON object now."
    )
