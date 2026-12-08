"""Scoring and honest explanation of graph connections.

The wording here is deliberate. A shared topic is *thematic overlap*; only literal references
(repo URL in a paper record, arXiv id / DOI in a README) are described as explicit links; and a
multi-hop path is described edge by edge so readers can judge each step.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

FACTUAL_RELS = {"CITES", "MENTIONS_PAPER", "REFERENCES_REPOSITORY", "AUTHORED_BY", "AFFILIATED_WITH", "OWNED_BY"}


@dataclass
class TopicBridge:
    paper_id: str
    paper_title: str
    paper_url: str | None
    repo_id: int
    repo_name: str
    repo_url: str | None
    stars: int | None
    year: int | None
    shared: list[dict]
    score: float = 0.0
    strength: str = "weak"
    specific_topics: list[str] = field(default_factory=list)
    generic_topics: list[str] = field(default_factory=list)

    @property
    def explanation(self) -> str:
        topics = ", ".join(self.specific_topics or self.generic_topics)
        return (f"'{self.paper_title}' and {self.repo_name} share the normalized topic(s) {topics}. "
                "This is thematic overlap established by source labels or literal term matches; "
                "it does not show that the repository implements the paper.")


def topic_weight(topic: dict) -> float:
    """Specific topics count more; very common topics (high degree) count less."""
    degree = max(int(topic.get("degree") or 2), 2)
    specificity = 1.0 / math.log2(degree + 1)
    confidence = ((topic.get("paper_conf") or 0.5) + (topic.get("repo_conf") or 0.5)) / 2
    generic_penalty = 0.25 if topic.get("generic") else 1.0
    return specificity * confidence * generic_penalty


def score_bridge(row: dict) -> TopicBridge:
    shared = sorted(row["shared"], key=topic_weight, reverse=True)
    score = round(sum(topic_weight(t) for t in shared), 3)
    specific = [t["name"] for t in shared if not t.get("generic")]
    generic = [t["name"] for t in shared if t.get("generic")]
    if len(specific) >= 3 and score >= 0.8:
        strength = "strong"
    elif len(specific) >= 2 or (specific and score >= 0.3):
        strength = "moderate"
    else:
        strength = "weak"
    return TopicBridge(
        paper_id=row["paper_id"], paper_title=row["paper_title"], paper_url=row.get("paper_url"),
        repo_id=row["repo_id"], repo_name=row["repo_name"], repo_url=row.get("repo_url"), stars=row.get("stars"),
        year=row.get("year"), shared=shared, score=score, strength=strength, specific_topics=specific, generic_topics=generic,
    )


def rank_bridges(rows: list[dict], *, limit: int = 15, include_weak: bool = False) -> list[TopicBridge]:
    bridges = [score_bridge(r) for r in rows]
    if not include_weak:
        bridges = [b for b in bridges if b.strength != "weak"]
    bridges.sort(key=lambda b: (b.score, len(b.specific_topics)), reverse=True)
    return bridges[:limit]


# ------------------------------------------------------------------------------ paths
def _short(name: str | None, n: int = 60) -> str:
    name = name or "?"
    return name if len(name) <= n else name[: n - 1] + "…"


def render_path(nodes: list[dict], rels: list[dict]) -> str:
    """'Paper: A -[CITES]-> Paper: B <-[MENTIONS_PAPER]- Repository: x/y' (direction preserved)."""
    parts = [f"{nodes[0]['label']}: {_short(nodes[0]['name'])}"]
    for i, rel in enumerate(rels):
        left, right = nodes[i], nodes[i + 1]
        forward = rel.get("start") == left.get("id")
        arrow = f" -[{rel['type']}]-> " if forward else f" <-[{rel['type']}]- "
        parts.append(arrow + f"{right['label']}: {_short(right['name'])}")
    return "".join(parts)


def _step(rel_type: str, start: dict, end: dict) -> str:
    s, e = f"'{_short(start['name'], 70)}'", f"'{_short(end['name'], 70)}'"
    return {
        "HAS_TOPIC": f"{s} is associated with the topic {e}",
        "CITES": f"{s} cites {e} (OpenAlex reference list)",
        "MENTIONS_PAPER": f"the README of {s} explicitly references {e}",
        "REFERENCES_REPOSITORY": f"the record of {s} links to the repository {e}",
        "AUTHORED_BY": f"{s} is authored by {e}",
        "AFFILIATED_WITH": f"{s} is affiliated with {e}",
        "OWNED_BY": f"{s} is owned by {e}",
    }.get(rel_type, f"{s} -{rel_type}- {e}")


def explain_path(nodes: list[dict], rels: list[dict]) -> tuple[str, str]:
    """Return (classification, explanation). Classification is 'documented' when every edge is a
    sourced fact (citations, explicit references, authorship) and 'thematic' when any step is a
    shared topic."""
    by_id = {n["id"]: n for n in nodes}
    steps = []
    for i, rel in enumerate(rels):
        start = by_id.get(rel.get("start"), nodes[i])
        end = by_id.get(rel.get("end"), nodes[i + 1])
        steps.append(_step(rel["type"], start, end))
    types = {r["type"] for r in rels}
    kind = "documented" if types <= FACTUAL_RELS else "thematic"
    tail = (" Every step is a sourced fact, but the end-to-end connection is indirect."
            if kind == "documented" else
            " At least one step is a shared topic, so this is an indirect, thematic connection.")
    return kind, "; ".join(steps) + "." + tail


def path_confidence(rels: list[dict]) -> float:
    """Heuristic: each factual hop keeps 0.9 of the confidence, each topic hop 0.6."""
    conf = 1.0
    for r in rels:
        conf *= 0.9 if r["type"] in FACTUAL_RELS else 0.6
    return round(conf, 3)
