"""Baseline vs BridgeFinder on the same questions and the same source data. Measured numbers only.

    python scripts/benchmark.py                  # offline replay of demo_snapshot/ (reproducible, no network)
    python scripts/benchmark.py --live --question "..." --question "..."   # live APIs (local cache reused)

Baseline - direct retrieval, no graph: the same search plan and queries (2 OpenAlex + 2 GitHub),
the same README reads, then connections found by one-hop comparison *within the current results*
(literal identifier matches, and shared normalized topics scored with the same bridge rules).
Nothing is kept between questions.

BridgeFinder - the full pipeline: reference following (README-citation search, README references,
repository URLs in papers, shared references), idempotent ingestion into a persistent Relate
store, bounded multi-hop traversal, discovery persistence and memory recall. Questions run in
order against the same store, so later questions can reuse earlier knowledge.

Both use a throwaway store in a temporary directory; the app graph is never opened. Results go
to data/benchmark/results.json and docs/EVALUATION.md.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(ROOT / "src"))

from bridgefinder.agents.investigator import QueryPlanner, SourceDiscoverer  # noqa: E402
from bridgefinder.config import load_settings  # noqa: E402
from bridgefinder.connectors.github import GitHubClient  # noqa: E402
from bridgefinder.connectors.openalex import OpenAlexClient  # noqa: E402
from bridgefinder.extraction.entities import utc_now  # noqa: E402
from bridgefinder.graph import queries as Q  # noqa: E402
from bridgefinder.graph.connection import GraphStore, relate_version  # noqa: E402
from bridgefinder.graph.integrity import run_checks  # noqa: E402
from bridgefinder.orchestrator import Orchestrator  # noqa: E402
from bridgefinder.reasoning.paths import rank_bridges  # noqa: E402

DEMO_QUESTIONS = [
    "Investigate how knowledge graphs can improve persistent memory in AI agents. Find relevant academic research "
    "and open-source implementations, then explain the connections.",
    "How are temporal knowledge graphs used for long-term memory in LLM agents?",
]


# ------------------------------------------------------------------------------ baseline
def baseline_run(question: str, discoverer: SourceDiscoverer, planner: QueryPlanner) -> dict:
    t0 = time.perf_counter()
    plan = planner.plan(question)
    bundle = discoverer.direct_retrieval(plan)
    papers, repos = bundle.papers, bundle.repos
    by_arxiv = {p.arxiv_id: p.openalex_id for p in papers if p.arxiv_id}
    by_doi = {p.doi: p.openalex_id for p in papers if p.doi}
    by_name = {r.full_name.lower(): r.github_id for r in repos}

    explicit: set[tuple[str, int]] = set()
    for r in repos:
        for ref in r.readme_refs:
            pid = by_arxiv.get(ref.value) if ref.kind == "arxiv" else by_doi.get(ref.value) if ref.kind == "doi" else None
            if pid:
                explicit.add((pid, r.github_id))
    for p in papers:
        for ref in p.github_refs:
            if ref.value in by_name:
                explicit.add((p.openalex_id, by_name[ref.value]))

    # shared normalized topics, scored with the same rules BridgeFinder uses (degree within these results)
    degree: dict[str, int] = {}
    for x in list(papers) + list(repos):
        for t in {t.canonical_id for t in x.topics}:
            degree[t] = degree.get(t, 0) + 1
    rows = []
    for p in papers:
        pt = {t.canonical_id: t for t in p.topics}
        for r in repos:
            shared = [{"id": tid, "name": pt[tid].name, "generic": pt[tid].generic, "degree": degree[tid],
                       "paper_conf": pt[tid].confidence, "repo_conf": rt.confidence}
                      for tid, rt in ((t.canonical_id, t) for t in r.topics) if tid in pt]
            if shared:
                rows.append({"paper_id": p.openalex_id, "paper_title": p.title, "repo_id": r.github_id,
                             "repo_name": r.full_name, "shared": shared})
    bridges = rank_bridges(rows, limit=10_000)
    return {
        "papers": len(papers), "repos": len(repos),
        "pairs_compared": len(papers) * len(repos),
        "explicit_links": len(explicit),
        "papers_with_explicit_code_link": len({p for p, _ in explicit}),
        "citation_lineage_paths": 0, "multi_hop_paths": 0, "foundational_papers": 0,
        "thematic_pairs": len(bridges), "strong_thematic_pairs": sum(1 for b in bridges if b.strength == "strong"),
        "known_before_run": 0, "papers_reused": 0, "repos_reused": 0, "links_into_earlier_knowledge": 0,
        "bridges_into_earlier_knowledge": 0, "discoveries_stored": 0, "discoveries_reconfirmed": 0,
        "seconds": round(time.perf_counter() - t0, 2),
    }


# ----------------------------------------------------------------------------- BridgeFinder
def bridgefinder_run(question: str, orch: Orchestrator) -> dict:
    t0 = time.perf_counter()
    res = orch.run(question)
    seconds = round(time.perf_counter() - t0, 2)
    s = res.analysis.summary()
    in_papers, in_repos = set(res.bundle.paper_ids()), set(res.bundle.repo_ids())
    links = res.analysis.explicit_links
    # all thematic pairs (the analysis keeps only the top 20 for display), scored graph-wide
    all_bridges = rank_bridges(Q.run(orch.store, Q.TOPIC_BRIDGES, paper_ids=list(in_papers), repo_ids=list(in_repos),
                                      limit=100_000), limit=10**6)
    inside = [b for b in all_bridges if b.paper_id in in_papers and b.repo_id in in_repos]
    a = res.answer
    return {
        "id": res.id,
        "papers": len(res.bundle.papers), "repos": len(res.bundle.repos),
        "explicit_links": len(links),
        "papers_with_explicit_code_link": len({l["paper_id"] for l in links}),
        "citation_lineage_paths": s["citation_lineage_paths"],
        "multi_hop_paths": len(res.analysis.paths),
        "documented_multi_hop_paths": sum(1 for p in res.analysis.paths if p["kind"] == "documented"),
        "foundational_papers": s["foundational_papers"],
        "pairs_compared": len(in_papers) * len(in_repos),
        "thematic_pairs": len(inside), "strong_thematic_pairs": sum(1 for b in inside if b.strength == "strong"),
        "known_before_run": len(res.recall.entities),
        "related_investigations": s["related_investigations"],
        "papers_reused": res.ingestion.papers_reused, "repos_reused": res.ingestion.repos_reused,
        "links_into_earlier_knowledge": sum(1 for l in links if l["paper_id"] not in in_papers or l["repo_id"] not in in_repos),
        "bridges_into_earlier_knowledge": len(all_bridges) - len(inside),
        "discoveries_stored": s["discoveries"], "discoveries_reconfirmed": s["discoveries_reconfirmed"],
        "findings": len(a.findings),
        "findings_direct_evidence": sum(1 for f in a.findings if f.basis == "direct_evidence"),
        "evidence_items": len(res.pack.items),
        "invalid_citations_removed": a.validation.get("invalid_citations_removed", 0),
        "answer_method": a.method,
        "verified_write": res.ingestion.verified,
        "seconds": seconds,
        "stage_seconds": res.timings,
    }


def _requests(oa: OpenAlexClient, gh: GitHubClient) -> int:
    return len(oa.http.touched) + len(gh.http.touched)


def run(questions: list[str], settings, tmp: Path) -> dict:
    cache = settings.http_cache_dir
    # independent clients per arm so request counts are separate (same recorded/cached data)
    b_oa = OpenAlexClient(cache, api_key=settings.openalex_api_key, email=settings.openalex_email, offline=settings.offline)
    b_gh = GitHubClient(cache, token=settings.github_token, offline=settings.offline)
    planner = QueryPlanner(settings.max_papers, settings.max_repos)
    b_disc = SourceDiscoverer(b_oa, b_gh, max_readmes=settings.max_readmes, max_reference_lookups=settings.max_reference_lookups)

    store = GraphStore(tmp / "benchmark.rl")
    o_oa = OpenAlexClient(cache, api_key=settings.openalex_api_key, email=settings.openalex_email, offline=settings.offline)
    o_gh = GitHubClient(cache, token=settings.github_token, offline=settings.offline)
    orch = Orchestrator(store, settings, openalex=o_oa, github=o_gh)
    rows = []
    try:
        for i, q in enumerate(questions, 1):
            before = _requests(b_oa, b_gh)
            base = baseline_run(q, b_disc, planner)
            base["requests"] = _requests(b_oa, b_gh) - before
            before = _requests(o_oa, o_gh)
            ot = bridgefinder_run(q, orch)
            ot["requests"] = _requests(o_oa, o_gh) - before
            rows.append({"question": q, "baseline": base, "bridgefinder": ot})
            print(f"[{i}/{len(questions)}] baseline: {base['explicit_links']} explicit links, {base['thematic_pairs']} thematic pairs | "
                  f"BridgeFinder: {ot['explicit_links']} explicit links ({ot['links_into_earlier_knowledge']} into earlier knowledge), "
                  f"{ot['citation_lineage_paths']} lineage paths, {ot['papers_reused']}+{ot['repos_reused']} reused")
        checks = run_checks(store)
        counts = store.counts()
    finally:
        store.close()
    return {"rows": rows, "integrity": {"passed": sum(c.ok for c in checks), "total": len(checks)}, "graph": counts}


# ------------------------------------------------------------------------------- report
METRICS = [
    ("papers", "Papers retrieved"),
    ("repos", "Repositories retrieved"),
    ("requests", "Source requests (distinct)"),
    ("explicit_links", "Explicit research-code links"),
    ("papers_with_explicit_code_link", "Papers with an explicit code link"),
    ("citation_lineage_paths", "Citation-lineage chains (paper -> cited paper <- README)"),
    ("multi_hop_paths", "Other multi-hop paths (documented, or thematic with 3+ hops)"),
    ("foundational_papers", "Foundational papers (cited by 2+ results)"),
    ("pairs_compared", "Paper x repository pairs in this run's results"),
    ("thematic_pairs", "...flagged as thematic overlap (moderate/strong)"),
    ("strong_thematic_pairs", "...flagged as strong"),
    ("known_before_run", "Relevant entities known before the run"),
    ("papers_reused", "Papers reused from memory"),
    ("repos_reused", "Repositories reused from memory"),
    ("links_into_earlier_knowledge", "Explicit links reaching earlier investigations"),
    ("discoveries_stored", "Discoveries stored"),
    ("discoveries_reconfirmed", "Discoveries re-confirmed"),
    ("seconds", "Wall time (s)"),
]


def to_markdown(result: dict, meta: dict) -> str:
    lines = [
        "# BridgeFinder evaluation: baseline vs graph investigation",
        "",
        f"Generated by `scripts/benchmark.py` on {meta['generated_at']} ({meta['mode']}; relate-db {meta['relate_db']}). "
        "Every number below was measured by that run; re-run the script to reproduce it.",
        "",
        "## Setup",
        "",
        f"- **Data:** {meta['data']}",
        f"- **Limits:** {meta['limits']}",
        "- **Baseline (direct retrieval, no graph):** the same search plan and queries (2 OpenAlex + 2 GitHub) and the same "
        "README reads; connections are found by one-hop comparison *within the current results*: literal identifier matches "
        "(arXiv id / DOI in a README, repository URL in a paper record) and shared normalized topics scored with the same "
        "bridge rules as BridgeFinder. Nothing persists between questions.",
        "- **BridgeFinder:** the full pipeline (reference following, idempotent ingestion into a persistent Relate store, bounded "
        "multi-hop traversal, discovery persistence, memory recall). Questions run in order against one store.",
        "- Both arms read identical source data (the same recorded or cached API responses) through separate clients.",
        "",
    ]
    for i, row in enumerate(result["rows"], 1):
        b, o = row["baseline"], row["bridgefinder"]
        lines += [f"## Question {i}", "", f"> {row['question']}", "",
                  "| Metric | Baseline | BridgeFinder |", "|---|---:|---:|"]
        for key, label in METRICS:
            lines.append(f"| {label} | {b.get(key, '-')} | {o.get(key, '-')} |")
        lines += ["",
                  f"BridgeFinder answer: {o['findings']} cited findings ({o['findings_direct_evidence']} on direct evidence), "
                  f"{o['evidence_items']} evidence items, {o['invalid_citations_removed']} invalid citations removed by validation, "
                  f"synthesis `{o['answer_method']}`; graph write verified: {o['verified_write']}. "
                  f"{o['documented_multi_hop_paths']} of the multi-hop paths are fully documented chains; "
                  f"{o['bridges_into_earlier_knowledge']} thematic pairs reach entities from earlier investigations.",
                  ""]
    rows = result["rows"]
    tot = lambda arm, k: sum(r[arm][k] for r in rows)  # noqa: E731
    lines += [
        "## Totals across questions", "",
        "| Metric | Baseline | BridgeFinder |", "|---|---:|---:|",
        f"| Explicit research-code links | {tot('baseline', 'explicit_links')} | {tot('bridgefinder', 'explicit_links')} |",
        f"| Citation-lineage chains | {tot('baseline', 'citation_lineage_paths')} | {tot('bridgefinder', 'citation_lineage_paths')} |",
        f"| Entities reused from memory | 0 | {tot('bridgefinder', 'papers_reused') + tot('bridgefinder', 'repos_reused')} |",
        f"| Source requests | {tot('baseline', 'requests')} | {tot('bridgefinder', 'requests')} |",
        f"| Wall time (s) | {round(tot('baseline', 'seconds'), 2)} | {round(tot('bridgefinder', 'seconds'), 2)} |",
        "",
        f"Integrity checks on the BridgeFinder graph after the run: {result['integrity']['passed']}/{result['integrity']['total']} passed.",
        "",
        "## How to read this",
        "",
        "- Explicit links are literal identifiers in the sources, so both arms find them with certainty; BridgeFinder finds more "
        "because it follows references (repositories whose README cites a retrieved paper, papers cited in READMEs) and because "
        "links persist: a README read in an earlier investigation links to a paper retrieved today.",
        "- Chains and multi-hop paths need graph traversal; the baseline's one-hop comparison cannot produce them by construction, "
        "so its zeros there are structural, not measured failures.",
        "- Thematic pairs (shared topics) are overlap, not evidence of implementation. The share of pairs flagged differs because "
        "the baseline weighs topic specificity within one small result set (most topics look rare), while BridgeFinder weighs it "
        "across the whole persistent graph. Without relevance labels, neither share is a quality score.",
        "- BridgeFinder costs more source requests and more time per question (reference following, ingestion, traversal). "
        + ("Offline replay excludes network latency; live runs are dominated by API response times." if meta["mode"].startswith("offline")
           else "Times include live API latency (cached responses are reused)."),
        "- No ground-truth relevance labels exist for these questions, so this benchmark does not claim precision or recall for "
        "thematic connections. Explicit links are verified by the integrity checks (each is backed by a literal identifier).",
        "",
        "Raw results: `data/benchmark/results.json`.",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true", help="use live APIs (with the local cache) instead of demo_snapshot/")
    ap.add_argument("--question", action="append", help="question (repeatable); default: the demo questions")
    ap.add_argument("--repeat", type=int, default=1, help="repeat the whole benchmark N times and report median times")
    ap.add_argument("--no-doc", action="store_true", help="do not write docs/EVALUATION.md")
    args = ap.parse_args()

    settings = load_settings(offline=not args.live, llm_provider="none")
    questions = args.question or DEMO_QUESTIONS
    if not args.live and args.question:
        print("Offline mode replays demo_snapshot/, which only contains the demo questions. Use --live for other questions.")
        return 2

    runs = []
    for k in range(args.repeat):
        with tempfile.TemporaryDirectory(prefix="bridgefinder-bench-") as tmp:
            print(f"Run {k + 1}/{args.repeat} ({'offline replay' if settings.offline else 'live APIs'})")
            runs.append(run(questions, settings, Path(tmp)))
    result = runs[-1]
    if args.repeat > 1:  # counts are deterministic; report median wall times
        for i, row in enumerate(result["rows"]):
            for arm in ("baseline", "bridgefinder"):
                row[arm]["seconds"] = round(statistics.median(r["rows"][i][arm]["seconds"] for r in runs), 2)

    meta = {
        "generated_at": utc_now(),
        "mode": "offline replay of demo_snapshot" if settings.offline else "live APIs with local cache",
        "relate_db": relate_version(),
        "data": ("recorded OpenAlex + GitHub responses in demo_snapshot/ (see its MANIFEST.json)" if settings.offline
                 else "live OpenAlex + GitHub REST APIs (responses cached in data/cache)"),
        "limits": {k: getattr(settings, k) for k in ("max_papers", "max_repos", "max_readmes", "max_reference_lookups")},
        "repeat": args.repeat,
        "synthesis": "deterministic (LLM disabled for comparability)",
    }
    out_dir = ROOT / "data" / "benchmark"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps({"meta": meta, **result}, indent=2, ensure_ascii=False, default=str),
                                          encoding="utf-8")
    if not args.no_doc:
        (ROOT / "docs" / "EVALUATION.md").write_text(to_markdown(result, meta), encoding="utf-8")
        print("Wrote docs/EVALUATION.md")
    print(f"Wrote {out_dir / 'results.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
