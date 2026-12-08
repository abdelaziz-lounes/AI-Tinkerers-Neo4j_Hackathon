"""End-to-end investigation pipeline.

plan -> recall memory -> discover sources -> ingest into Relate (verified) -> traverse graph ->
persist discoveries -> synthesize cited answer -> store the investigation.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable

from .agents.analyst import AnalysisResult, GraphAnalyst, MemoryRecall
from .agents.investigator import DiscoveryBundle, QueryPlanner, SourceDiscoverer
from .agents.synthesizer import InvestigationAnswer, Synthesizer
from .config import Settings
from .connectors.github import GitHubClient
from .connectors.openalex import OpenAlexClient
from .extraction.entities import SearchPlan, stable_id
from .graph import queries as Q
from .graph.connection import GraphStore
from .graph.ingestion import GraphIngestor, IngestionReport
from .graph.schema import ensure_schema
from .llm.provider import ProviderStatus, get_provider
from .reasoning.evidence import EvidencePack


@dataclass
class ProgressEvent:
    stage: str
    message: str
    elapsed: float


@dataclass
class InvestigationResult:
    id: str
    question: str
    plan: SearchPlan
    recall: MemoryRecall
    bundle: DiscoveryBundle
    ingestion: IngestionReport
    analysis: AnalysisResult
    answer: InvestigationAnswer
    pack: EvidencePack
    timings: dict = field(default_factory=dict)
    mode: str = "live"
    llm_label: str = "Deterministic synthesis"
    log: list[ProgressEvent] = field(default_factory=list)

    def stats(self) -> dict:
        return {
            "mode": self.mode,
            "llm": self.llm_label,
            "timings": self.timings,
            "discovery": self.bundle.counts,
            "warnings": self.bundle.warnings,
            "ingestion": asdict(self.ingestion),
            "analysis": self.analysis.summary(),
            "memory": {"known_entities_before": len(self.recall.entities),
                       "prior_investigations": len(self.recall.investigations),
                       "papers_reused": self.ingestion.papers_reused, "repos_reused": self.ingestion.repos_reused},
        }


def new_investigation_id(question: str) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"inv_{ts}_{stable_id(question, time.time())[:6]}"


class Orchestrator:
    def __init__(self, store: GraphStore, settings: Settings, *, openalex: OpenAlexClient, github: GitHubClient,
                 provider_status: ProviderStatus | None = None) -> None:
        self.store = store
        self.settings = settings
        self.provider_status = provider_status or ProviderStatus(None, "Deterministic synthesis", "")
        # Offline replay must reproduce recorded requests exactly, so planning stays rule-based there.
        plan_llm = self.provider_status.provider if settings.llm_planning and not settings.offline else None
        self.planner = QueryPlanner(settings.max_papers, settings.max_repos, llm=plan_llm)
        self.discoverer = SourceDiscoverer(openalex, github, max_readmes=settings.max_readmes,
                                           max_reference_lookups=settings.max_reference_lookups)
        self.ingestor = GraphIngestor(store)
        self.analyst = GraphAnalyst(store)
        self.synthesizer = Synthesizer(self.provider_status.provider)
        ensure_schema(store)

    @classmethod
    def from_settings(cls, settings: Settings, store: GraphStore) -> "Orchestrator":
        cache = settings.http_cache_dir
        openalex = OpenAlexClient(cache, api_key=settings.openalex_api_key, email=settings.openalex_email,
                                  offline=settings.offline, timeout=settings.http_timeout)
        github = GitHubClient(cache, token=settings.github_token, offline=settings.offline, timeout=settings.http_timeout)
        return cls(store, settings, openalex=openalex, github=github, provider_status=get_provider(settings))

    def run(self, question: str, progress: Callable[[ProgressEvent], None] | None = None,
            inv_id: str | None = None) -> InvestigationResult:
        question = " ".join(question.split())
        if not question:
            raise ValueError("Please enter a question.")
        t0 = time.perf_counter()
        timings: dict[str, float] = {}
        events: list[ProgressEvent] = []

        def emit(stage: str, message: str) -> None:
            ev = ProgressEvent(stage, message, round(time.perf_counter() - t0, 2))
            events.append(ev)
            if progress:
                progress(ev)

        def mark(name: str, start: float) -> None:
            timings[name] = round(time.perf_counter() - start, 2)

        inv_id = inv_id or new_investigation_id(question)
        s = time.perf_counter()
        if self.planner.llm is not None:
            emit("plan", f"Planning research directions with {self.provider_status.label}…")
        plan = self.planner.plan(question)
        directions = f" | Directions: {'; '.join(plan.research_directions)}" if plan.research_directions else ""
        emit("plan", f"Focus: {plan.main_topic}{directions} | OpenAlex: {plan.openalex_queries} | GitHub: {plan.github_queries}")
        mark("plan", s)

        s = time.perf_counter()
        recall = self.analyst.recall(plan, exclude_inv=inv_id)
        emit("memory", f"Graph memory: {recall.known_papers} papers and {recall.known_repos} repositories already known for "
                       f"these topics; {len(recall.investigations)} earlier related investigation(s)")
        mark("memory", s)

        self.ingestor.upsert_investigation(inv_id, plan, status="running")
        try:
            s = time.perf_counter()
            bundle = self.discoverer.discover(plan, progress=emit)
            if not bundle.papers and not bundle.repos:
                if self.settings.offline:
                    raise RuntimeError("Offline mode replays a recorded snapshot, and this question was not recorded. "
                                       f"Recorded questions are listed in {self.settings.snapshot_dir / 'MANIFEST.json'}; "
                                       "set BRIDGEFINDER_OFFLINE=0 to query the live APIs.")
                raise RuntimeError("No sources could be retrieved. " + " ".join(bundle.warnings[:2]))
            emit("discover", f"Retrieved {len(bundle.papers)} papers and {len(bundle.repos)} repositories")
            mark("discover", s)

            s = time.perf_counter()
            report = self.ingestor.ingest(inv_id, bundle.papers, bundle.repos)
            emit("ingest", f"Graph updated: {report.papers_new} new / {report.papers_reused} reused papers, "
                           f"{report.repos_new} new / {report.repos_reused} reused repositories, {report.explicit_links} explicit "
                           f"links, {report.citation_links} citations - verified: {report.verified}")
            mark("ingest", s)

            s = time.perf_counter()
            ranked_papers = [p.openalex_id for p in bundle.papers if p.role == "search_result"][:5]
            ranked_repos = [r.github_id for r in bundle.repos][:5]
            analysis = self.analyst.analyze(inv_id, bundle.paper_ids(), bundle.repo_ids(),
                                            path_papers=ranked_papers, path_repos=ranked_repos)
            self.analyst.persist(inv_id, analysis)
            summ = analysis.summary()
            emit("analyze", f"Traversal: {summ['explicit_links']} explicit links, {summ['topic_bridges']} topic bridges, "
                            f"{summ['citation_lineage_paths']} citation-lineage paths, {summ['multi_hop_paths']} multi-hop paths, "
                            f"{summ['discoveries']} discoveries ({summ['discoveries_reconfirmed']} re-confirmed)")
            mark("analyze", s)

            s = time.perf_counter()
            answer, pack = self.synthesizer.synthesize(question, plan, bundle, analysis, recall)
            emit("synthesize", f"Answer: {len(answer.findings)} cited findings ({answer.method})")
            mark("synthesize", s)
        except Exception as exc:
            self.ingestor.finish_investigation(inv_id, "failed", None, {"error": str(exc)[:300]})
            raise

        timings["total"] = round(time.perf_counter() - t0, 2)
        result = InvestigationResult(
            id=inv_id, question=question, plan=plan, recall=recall, bundle=bundle, ingestion=report, analysis=analysis,
            answer=answer, pack=pack, timings=timings, mode="offline replay" if self.settings.offline else "live",
            llm_label=self.provider_status.label, log=events,
        )
        self.ingestor.finish_investigation(
            inv_id, "completed",
            {"answer": answer.model_dump(), "evidence": [i.model_dump() for i in pack.items]},
            result.stats(),
        )
        emit("done", f"Investigation stored as {inv_id} in {timings['total']}s")
        return result


# ---------------------------------------------------------------------- history access
def list_investigations(store: GraphStore, limit: int = 25) -> list[dict]:
    """Past questions, newest first, with what each one found and what it reused from earlier ones."""
    rows = Q.run(store, Q.LIST_INVESTIGATIONS, limit=limit)
    for row in rows:
        stats = json.loads(row.pop("stats_json", None) or "{}")
        mem = stats.get("memory") or {}
        row["memory"] = {"prior_investigations": mem.get("prior_investigations", 0),
                         "papers_reused": mem.get("papers_reused", 0), "repos_reused": mem.get("repos_reused", 0),
                         "reconfirmed": (stats.get("analysis") or {}).get("discoveries_reconfirmed", 0)}
    return rows


def load_investigation(store: GraphStore, inv_id: str) -> dict | None:
    """Stored answer + stats, plus connections recomputed against the *current* graph."""
    rows = Q.run(store, Q.INVESTIGATION_RECORD, id=inv_id)
    if not rows:
        return None
    rec = rows[0]
    stored = json.loads(rec.get("answer_json") or "{}")
    scope = Q.run(store, Q.INVESTIGATION_SCOPE, id=inv_id)
    paper_ids = [r["key"] for r in scope if r["kind"] == "Paper"]
    repo_ids = [int(r["key"]) for r in scope if r["kind"] == "Repository"]
    analysis = GraphAnalyst(store).analyze(inv_id, paper_ids, repo_ids,
                                           path_papers=[r["key"] for r in scope if r["kind"] == "Paper" and r.get("role") == "search_result"][:5],
                                           path_repos=repo_ids[:5])
    return {
        "id": rec["id"], "question": rec["query"], "status": rec["status"], "created_at": rec["created_at"],
        "plan": json.loads(rec.get("plan_json") or "{}"), "stats": json.loads(rec.get("stats_json") or "{}"),
        "answer": InvestigationAnswer.model_validate(stored["answer"]) if stored.get("answer") else None,
        "pack": EvidencePack(items=stored.get("evidence", [])),
        "analysis": analysis,
    }
