"""Graph analyst agent: memory recall and multi-hop investigation of the persistent graph."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..extraction.entities import SearchPlan
from ..graph import queries as Q
from ..graph.connection import GraphStore
from ..graph.traversal import shortest_paths
from ..reasoning.discovery import DiscoveryRecord, evidence_index, persist_discoveries, pick_evidence
from ..reasoning.paths import TopicBridge, explain_path, path_confidence, rank_bridges, render_path


@dataclass
class MemoryRecall:
    """What the graph already knew *before* this investigation fetched anything."""

    entities: list[dict] = field(default_factory=list)
    investigations: list[dict] = field(default_factory=list)

    @property
    def known_papers(self) -> int:
        return sum(1 for e in self.entities if e["kind"] == "Paper")

    @property
    def known_repos(self) -> int:
        return sum(1 for e in self.entities if e["kind"] == "Repository")


@dataclass
class AnalysisResult:
    inv_id: str
    paper_ids: list[str]
    repo_ids: list[int]
    bridges: list[TopicBridge] = field(default_factory=list)
    explicit_links: list[dict] = field(default_factory=list)
    citation_lineage: list[dict] = field(default_factory=list)
    foundational: list[dict] = field(default_factory=list)
    co_citations: list[dict] = field(default_factory=list)
    direct_citations: list[dict] = field(default_factory=list)
    researchers: list[dict] = field(default_factory=list)
    institutions: list[dict] = field(default_factory=list)
    paths: list[dict] = field(default_factory=list)
    related_investigations: list[dict] = field(default_factory=list)
    discoveries: list[DiscoveryRecord] = field(default_factory=list)
    discovery_stats: dict = field(default_factory=dict)

    def summary(self) -> dict:
        return {
            "explicit_links": len(self.explicit_links),
            "topic_bridges": len(self.bridges),
            "strong_topic_bridges": sum(1 for b in self.bridges if b.strength == "strong"),
            "citation_lineage_paths": len(self.citation_lineage),
            "multi_hop_paths": len(self.paths),
            "foundational_papers": len(self.foundational),
            "co_citation_pairs": len(self.co_citations),
            "direct_citations": len(self.direct_citations),
            "researchers_bridging": len(self.researchers),
            "related_investigations": len(self.related_investigations),
            "discoveries": len(self.discoveries),
            "discoveries_reconfirmed": self.discovery_stats.get("reconfirmed", 0),
        }

    def to_dict(self) -> dict:
        d = asdict(self)
        d["bridges"] = [{**asdict(b), "explanation": b.explanation} for b in self.bridges]
        d["discoveries"] = [{**asdict(x), "id": x.id} for x in self.discoveries]
        return d


class GraphAnalyst:
    def __init__(self, store: GraphStore) -> None:
        self.store = store

    # ------------------------------------------------------------------ memory
    def recall(self, plan: SearchPlan, *, exclude_inv: str = "") -> MemoryRecall:
        if not plan.focus_topics:
            return MemoryRecall()
        entities = Q.run(self.store, Q.PRIOR_ENTITIES_FOR_TOPICS, topic_ids=plan.focus_topics, limit=30)
        investigations = Q.run(self.store, Q.PRIOR_INVESTIGATIONS_FOR_TOPICS, topic_ids=plan.focus_topics,
                               exclude=exclude_inv, limit=5)
        return MemoryRecall(entities=entities, investigations=investigations)

    # --------------------------------------------------------------- analysis
    def analyze(self, inv_id: str, paper_ids: list[str], repo_ids: list[int], *,
                path_papers: list[str] | None = None, path_repos: list[int] | None = None) -> AnalysisResult:
        res = AnalysisResult(inv_id=inv_id, paper_ids=paper_ids, repo_ids=repo_ids)
        scope = {"paper_ids": paper_ids, "repo_ids": repo_ids}

        bridge_rows = Q.run(self.store, Q.TOPIC_BRIDGES, **scope, limit=600)
        res.bridges = rank_bridges(bridge_rows, limit=20)
        res.explicit_links = Q.run(self.store, Q.EXPLICIT_LINKS, **scope, limit=40)
        res.citation_lineage = Q.run(self.store, Q.CITATION_TO_IMPLEMENTATION, paper_ids=paper_ids, limit=20)
        res.foundational = Q.run(self.store, Q.FOUNDATIONAL_PAPERS, paper_ids=paper_ids, limit=8)
        res.co_citations = Q.run(self.store, Q.CO_CITATION_PAIRS, paper_ids=paper_ids, limit=10)
        res.direct_citations = Q.run(self.store, Q.DIRECT_CITATIONS, paper_ids=paper_ids, limit=40)
        res.researchers = Q.run(self.store, Q.SHARED_AUTHORS, paper_ids=paper_ids, limit=10)
        res.institutions = Q.run(self.store, Q.TOP_INSTITUTIONS, paper_ids=paper_ids, limit=8)
        res.related_investigations = Q.run(self.store, Q.RELATED_INVESTIGATIONS, inv_id=inv_id, limit=5)
        res.paths = self._multi_hop_paths(res, path_papers or paper_ids[:5], path_repos or repo_ids[:5])
        return res

    def _multi_hop_paths(self, res: AnalysisResult, papers: list[str], repos: list[int], keep: int = 8) -> list[dict]:
        """Shortest knowledge paths between top papers and top repositories (incl. repositories
        reached through bridges, which may come from earlier investigations)."""
        explicit_pairs = {(l["paper_id"], l["repo_id"]) for l in res.explicit_links}
        bridge_repos = [b.repo_id for b in res.bridges[:6]]
        repo_pool = list(dict.fromkeys(list(repos) + bridge_repos))[:8]
        pairs = [(p, r) for p in papers[:5] for r in repo_pool if (p, r) not in explicit_pairs]
        # 1) documented chains: shortest path over sourced facts only (citations, explicit references,
        #    authorship, affiliation, ownership) - a shared topic would otherwise always win as the
        #    2-hop shortcut and hide these.
        documented = shortest_paths(self.store, pairs, max_hops=5, factual_only=True)
        have = {(f["paper_id"], f["repo_id"]) for f in documented}
        # 2) thematic paths for the remaining pairs (may include topic hops)
        thematic = shortest_paths(self.store, [pr for pr in pairs if pr not in have], max_hops=5)
        lineage = {(c["paper_id"], c["via_id"], c["repo_id"]) for c in res.citation_lineage}
        out, seen = [], set()
        for f in documented + thematic:
            rendered = render_path(f["nodes"], f["rels"])
            if rendered in seen:
                continue
            seen.add(rendered)
            kind, explanation = explain_path(f["nodes"], f["rels"])
            length = len(f["rels"])
            if kind == "thematic" and length == 2:
                continue  # paper -topic- repo: already reported as a topic bridge
            if length == 2 and {r["type"] for r in f["rels"]} == {"CITES", "MENTIONS_PAPER"} and \
                    (f["paper_id"], f["nodes"][1]["key"], f["repo_id"]) in lineage:
                continue  # already reported as a citation-lineage chain
            out.append({**f, "length": length, "rendered": rendered, "kind": kind,
                        "explanation": explanation, "confidence": path_confidence(f["rels"])})
        # documented chains first, then higher-confidence / shorter ones
        out.sort(key=lambda p: (p["kind"] != "documented", -p["confidence"], p["length"]))
        diverse, per_paper, per_repo = [], {}, {}
        for p in out:  # keep the set diverse: at most 2 paths per paper and 3 per repository
            if per_paper.get(p["paper_id"], 0) >= 2 or per_repo.get(p["repo_id"], 0) >= 3:
                continue
            per_paper[p["paper_id"]] = per_paper.get(p["paper_id"], 0) + 1
            per_repo[p["repo_id"]] = per_repo.get(p["repo_id"], 0) + 1
            diverse.append(p)
        return diverse[:keep]

    # ------------------------------------------------------------- discoveries
    def build_discoveries(self, res: AnalysisResult) -> list[DiscoveryRecord]:
        ev = evidence_index(self.store, res.paper_ids + [p["id"] for p in res.foundational],
                            res.repo_ids + [b.repo_id for b in res.bridges])
        paper_types = ("paper_abstract",)
        repo_types = ("repository_readme", "repository_description")
        out: list[DiscoveryRecord] = []

        for link in res.explicit_links:
            ev_ids = [link["evidence_id"]] if link.get("evidence_id") else []
            ev_ids += pick_evidence(ev, link["paper_id"], paper_types)
            where = "the paper record links to the repository" if link["rel"] == "REFERENCES_REPOSITORY" \
                else f"the repository README cites it ({link.get('reference_kind')}: {link.get('reference_value')})"
            out.append(DiscoveryRecord(
                kind="explicit_reference", title=f"{link['repo_name']} ↔ {link['paper_title'][:80]}",
                explanation=f"Explicit cross-reference: {where}. This shows a documented link, not necessarily an implementation.",
                confidence=1.0, method=link.get("method") or "explicit_identifier_match",
                paper_ids=[link["paper_id"]], repo_ids=[link["repo_id"]], evidence_ids=ev_ids))

        for b in res.bridges[:10]:
            if b.strength == "weak":
                continue
            topic_ids = [t["id"] for t in b.shared if not t.get("generic")][:4]
            conf = round(min(0.85, 0.3 + 0.15 * len(b.specific_topics)), 2)
            out.append(DiscoveryRecord(
                kind="topic_bridge", title=f"{b.repo_name} ~ {b.paper_title[:80]}", explanation=b.explanation,
                confidence=conf, method="shared_normalized_topics",
                paper_ids=[b.paper_id], repo_ids=[b.repo_id], via_topic_ids=topic_ids,
                evidence_ids=pick_evidence(ev, b.paper_id, paper_types) + pick_evidence(ev, str(b.repo_id), repo_types)))

        for c in res.citation_lineage[:8]:
            out.append(DiscoveryRecord(
                kind="citation_lineage", title=f"{c['repo_name']} → {c['via_title'][:50]} ← {c['paper_title'][:50]}",
                explanation=(f"'{c['paper_title']}' cites '{c['via_title']}', and the README of {c['repo_name']} explicitly "
                             "references that cited paper. Indirect (3-hop) connection through the research lineage."),
                confidence=0.7, method="graph_traversal:CITES+MENTIONS_PAPER",
                paper_ids=[c["paper_id"]], repo_ids=[c["repo_id"]], via_paper_ids=[c["via_id"]],
                evidence_ids=([c["evidence_id"]] if c.get("evidence_id") else []) + pick_evidence(ev, c["paper_id"], paper_types)))

        for p in res.paths[:6]:
            if p["length"] < 3 and p["kind"] != "documented":
                continue
            topics = [n["key"] for n in p["nodes"] if n["label"] == "Topic"]
            vias = [n["key"] for n in p["nodes"][1:-1] if n["label"] == "Paper"]
            out.append(DiscoveryRecord(
                kind="multi_hop_path", title=p["rendered"][:160], explanation=p["explanation"],
                confidence=p["confidence"], method=f"graph_shortest_path:{p['kind']}",
                paper_ids=[p["paper_id"]], repo_ids=[p["repo_id"]], via_topic_ids=topics, via_paper_ids=vias,
                evidence_ids=pick_evidence(ev, p["paper_id"], paper_types) + pick_evidence(ev, str(p["repo_id"]), repo_types)))

        for r in res.researchers[:5]:
            if not r.get("papers_elsewhere"):
                continue
            out.append(DiscoveryRecord(
                kind="researcher_bridge", title=f"{r['name']} connects this investigation to earlier knowledge",
                explanation=(f"{r['name']} authored {len(r['papers_in_scope'])} paper(s) in this investigation and "
                             f"{len(r['papers_elsewhere'])} other paper(s) already in the graph."),
                confidence=0.9, method="graph_traversal:AUTHORED_BY", author_ids=[r["id"]]))
        return out

    def persist(self, inv_id: str, res: AnalysisResult) -> None:
        res.discoveries = self.build_discoveries(res)
        res.discovery_stats = persist_discoveries(self.store, inv_id, res.discoveries)
