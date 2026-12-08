"""Synthesizer agent: evidence pack -> validated, cited answer.

With an LLM configured, the model writes findings from the evidence pack; the output is then
validated (schema, citation ids, basis vs. evidence type). Without one - or if the model fails
validation - a deterministic synthesis assembles findings directly from graph evidence and is
labelled as such.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from ..extraction.entities import SearchPlan
from ..llm.prompts import ANSWER_SCHEMA, SYNTHESIS_SYSTEM, synthesis_user_prompt
from ..llm.provider import LLMError, LLMProvider
from ..reasoning.evidence import EvidencePack
from .analyst import AnalysisResult, MemoryRecall
from .investigator import DiscoveryBundle

CITE_RE = re.compile(r"\[([A-Z]\d{1,3})\]")


class Finding(BaseModel):
    title: str
    statement: str
    basis: Literal["direct_evidence", "graph_inference"]
    citations: list[str] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low"] = "medium"


class InvestigationAnswer(BaseModel):
    summary: str
    findings: list[Finding] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    method: str = "deterministic"
    validation: dict = Field(default_factory=dict)


class _LLMAnswer(BaseModel):
    summary: str
    findings: list[Finding]
    limitations: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------------ evidence pack
def build_evidence_pack(bundle: DiscoveryBundle, analysis: AnalysisResult, recall: MemoryRecall) -> EvidencePack:
    pack = EvidencePack()
    papers = {p.openalex_id: p for p in bundle.papers}
    repos = {r.github_id: r for r in bundle.repos}

    for p in bundle.papers[:15]:
        authors = ", ".join(a.name for a in p.authors[:3]) + (" et al." if len(p.authors) > 3 else "")
        meta = f"{p.publication_year or 'n.d.'}; {authors}; cited by {p.cited_by_count}; role: {p.role.replace('_', ' ')}"
        pack.add("paper", p.title, url=p.url, excerpt=f"{meta}. {(p.abstract or 'No abstract available in OpenAlex.')[:380]}",
                 direct=True, keys=[p.openalex_id])
    for r in bundle.repos[:15]:
        desc = r.readme_excerpt or r.description or "No description."
        meta = f"{r.stars}★ {r.language or ''}; topics: {', '.join(r.github_topics[:6]) or 'none'}; role: {r.role.replace('_', ' ')}"
        pack.add("repository", r.full_name, url=r.url, excerpt=f"{meta}. {desc[:380]}", direct=True, keys=[str(r.github_id)])

    for link in analysis.explicit_links:
        if link["rel"] == "MENTIONS_PAPER":
            title = f"README of {link['repo_name']} references '{link['paper_title']}'"
        else:
            title = f"Record of '{link['paper_title']}' links to {link['repo_name']}"
        pack.add("explicit_link", title, url=link.get("repo_url"), excerpt=link.get("excerpt") or "", direct=True,
                 keys=[link["paper_id"], str(link["repo_id"])])

    for b in analysis.bridges[:8]:
        topics = ", ".join(t["name"] + (" (generic)" if t.get("generic") else "") for t in b.shared[:5])
        pack.add("topic_bridge", f"{b.paper_title[:70]} ~ {b.repo_name}", url=b.repo_url,
                 excerpt=f"Shared normalized topics: {topics}. Strength {b.strength}, score {b.score}. Thematic overlap only.",
                 direct=False, keys=[b.paper_id, str(b.repo_id)])

    for c in analysis.citation_lineage[:6]:
        pack.add("path", f"{c['paper_title'][:60]} → {c['via_title'][:50]} ← {c['repo_name']}", url=c.get("repo_url"),
                 excerpt=(f"'{c['paper_title']}' cites '{c['via_title']}'; the README of {c['repo_name']} explicitly "
                          f"references '{c['via_title']}'. README excerpt: {c.get('excerpt') or ''}"),
                 direct=False, keys=[c["paper_id"], c["via_id"], str(c["repo_id"])])
    for p in analysis.paths[:5]:
        pack.add("path", p["rendered"][:140], excerpt=p["explanation"], direct=False,
                 keys=[p["paper_id"], str(p["repo_id"])])

    for f in analysis.foundational[:5]:
        pack.add("citation", f"Foundational: {f['title']}", url=f.get("url"),
                 excerpt=f"Cited by {f['cited_by_in_scope']} retrieved papers, e.g. {'; '.join(t[:60] for t in f['citing'][:3])}.",
                 direct=True, keys=[f["id"]])
    for c in analysis.co_citations[:3]:
        pack.add("citation", f"Co-citation: {c['a_title'][:50]} & {c['b_title'][:50]}",
                 excerpt=f"Both cite {c['n_shared']} common works, e.g. {'; '.join(t[:60] for t in c['shared_refs'][:3])}.",
                 direct=True, keys=[c["a_id"], c["b_id"]])

    for r in analysis.researchers[:4]:
        inst = f" ({', '.join(r['institutions'][:2])})" if r.get("institutions") else ""
        pack.add("researcher", f"{r['name']}{inst}",
                 excerpt=(f"Authored in this investigation: {'; '.join(t[:60] for t in r['papers_in_scope'][:3])}. "
                          f"Other papers already in the graph: {'; '.join(t[:60] for t in r['papers_elsewhere'][:3]) or 'none'}."),
                 direct=True, keys=[r["id"]])

    for inv in analysis.related_investigations[:3]:
        pack.add("memory", f"Earlier investigation: {inv['query'][:100]}",
                 excerpt=(f"Shares {inv['shared_entities']} entities with this investigation, e.g. "
                          f"{'; '.join(str(e)[:60] for e in inv['examples'][:3])}."),
                 direct=True, keys=[inv["id"]])
    if recall.entities and not analysis.related_investigations:
        names = "; ".join(e["name"][:60] for e in recall.entities[:4])
        pack.add("memory", "Entities already in the graph before this investigation",
                 excerpt=f"{len(recall.entities)} known papers/repositories matched the focus topics, e.g. {names}.", direct=True)
    del papers, repos
    return pack


# --------------------------------------------------------------------------- validation
def validate_answer(answer: InvestigationAnswer, pack: EvidencePack) -> InvestigationAnswer:
    """Enforce the evidence contract: only known citations, every finding cited, and a finding
    is 'direct_evidence' only if at least one cited item is direct."""
    valid = pack.refs()
    removed_citations = 0
    dropped_findings = 0
    downgraded = 0
    kept: list[Finding] = []
    for f in answer.findings:
        good = [c for c in dict.fromkeys(f.citations) if c in valid]
        removed_citations += len(f.citations) - len(good)
        stmt_refs = CITE_RE.findall(f.statement)
        bad_inline = [r for r in stmt_refs if r not in valid]
        statement = f.statement
        for r in bad_inline:
            statement = statement.replace(f"[{r}]", "")
            removed_citations += 1
        good = list(dict.fromkeys(good + [r for r in stmt_refs if r in valid]))
        if not good:
            dropped_findings += 1
            continue
        basis = f.basis
        if basis == "direct_evidence" and not any(pack.get(c).direct for c in good if pack.get(c)):
            basis = "graph_inference"
            downgraded += 1
        kept.append(f.model_copy(update={"citations": good, "statement": statement.strip(), "basis": basis}))
    summary = answer.summary
    for r in CITE_RE.findall(summary):
        if r not in valid:
            summary = summary.replace(f"[{r}]", "")
            removed_citations += 1
    return answer.model_copy(update={
        "summary": summary.strip(),
        "findings": kept,
        "validation": {**answer.validation, "findings_in": len(answer.findings), "findings_kept": len(kept),
                       "findings_dropped_uncited": dropped_findings, "invalid_citations_removed": removed_citations,
                       "basis_downgraded": downgraded, "evidence_items": len(pack.items)},
    })


# ------------------------------------------------------------------------ deterministic
def deterministic_answer(question: str, plan: SearchPlan, bundle: DiscoveryBundle, analysis: AnalysisResult,
                         recall: MemoryRecall, pack: EvidencePack) -> InvestigationAnswer:
    findings: list[Finding] = []
    ref = pack.ref_for_key

    top_papers = [p for p in bundle.papers if p.role == "search_result"][:3]
    if top_papers:
        cites = [r for r in (ref("paper", p.openalex_id) for p in top_papers) if r]
        listing = "; ".join(f"'{p.title}' ({p.publication_year or 'n.d.'}) [{c}]" for p, c in zip(top_papers, cites))
        findings.append(Finding(title="Most relevant research", basis="direct_evidence", citations=cites, confidence="high",
                                statement=f"The highest-ranked OpenAlex works for {plan.main_topic} are {listing}."))
    top_repos = [r for r in bundle.repos if r.role == "search_result"][:3]
    if top_repos:
        cites = [c for c in (ref("repository", str(r.github_id)) for r in top_repos) if c]
        listing = "; ".join(f"{r.full_name} ({r.stars}★) [{c}]" for r, c in zip(top_repos, cites))
        findings.append(Finding(title="Most relevant open-source projects", basis="direct_evidence", citations=cites,
                                confidence="high", statement=f"The highest-ranked GitHub repositories are {listing}."))

    explicit_refs = [i for i in pack.items if i.kind == "explicit_link"]
    if explicit_refs:
        listing = "; ".join(f"{i.title} [{i.ref}]" for i in explicit_refs[:4])
        findings.append(Finding(title="Explicit research-to-code references", basis="direct_evidence", confidence="high",
                                citations=[i.ref for i in explicit_refs[:4]],
                                statement=(f"{len(explicit_refs)} explicit cross-reference(s) were found in the sources: {listing}. "
                                           "Each is a literal identifier in a README or paper record; it documents a link, "
                                           "not necessarily an implementation.")))
    bridges = [i for i in pack.items if i.kind == "topic_bridge"][:3]
    if bridges:
        lines = []
        for item, b in zip(bridges, analysis.bridges[:3]):
            topics = ", ".join(b.specific_topics[:3]) or ", ".join(b.generic_topics[:2])
            lines.append(f"'{b.paper_title[:70]}' and {b.repo_name} share {topics} [{item.ref}]")
        findings.append(Finding(title="Research-to-Reality topic bridges", basis="graph_inference", confidence="medium",
                                citations=[i.ref for i in bridges],
                                statement="; ".join(lines) + ". These are thematic overlaps in the graph, not evidence that "
                                          "a repository implements a paper."))
    paths = [i for i in pack.items if i.kind == "path"][:3]
    if paths:
        findings.append(Finding(title="Indirect multi-hop connections", basis="graph_inference", confidence="medium",
                                citations=[i.ref for i in paths],
                                statement="Graph traversal found indirect chains: " + " | ".join(
                                    f"{i.title} [{i.ref}]" for i in paths) + ". Each hop is shown with its relationship type."))
    citations = [i for i in pack.items if i.kind == "citation"][:3]
    if citations:
        findings.append(Finding(title="Shared research foundations", basis="direct_evidence", confidence="high",
                                citations=[i.ref for i in citations],
                                statement="Citation structure from OpenAlex: " + "; ".join(
                                    f"{i.title} — {i.excerpt[:120]} [{i.ref}]" for i in citations)))
    researchers = [i for i in pack.items if i.kind == "researcher"][:3]
    if researchers:
        findings.append(Finding(title="Researchers connecting the work", basis="direct_evidence", confidence="medium",
                                citations=[i.ref for i in researchers],
                                statement="Authors linking several papers in the graph: " + "; ".join(
                                    f"{i.title} [{i.ref}]" for i in researchers) + "."))
    memory = [i for i in pack.items if i.kind == "memory"][:3]
    if memory:
        findings.append(Finding(title="Reused knowledge from earlier investigations", basis="direct_evidence",
                                confidence="high", citations=[i.ref for i in memory],
                                statement=" ".join(f"{i.title}: {i.excerpt} [{i.ref}]" for i in memory)))

    s = analysis.summary()
    summary = (
        f"For “{plan.main_topic}”, BridgeFinder retrieved {len(bundle.papers)} papers (OpenAlex) and {len(bundle.repos)} "
        f"repositories (GitHub) and linked them in the persistent Relate graph. Traversal found {s['explicit_links']} explicit "
        f"research-to-code reference(s), {s['topic_bridges']} topic bridge(s) ({s['strong_topic_bridges']} strong), "
        f"{s['citation_lineage_paths']} citation-lineage path(s) and {s['multi_hop_paths']} multi-hop path(s). "
        f"{len(recall.entities)} relevant entities were already in memory before this run"
        + (f", and {s['related_investigations']} earlier investigation(s) overlap with this one." if s["related_investigations"] else ".")
    )
    return InvestigationAnswer(summary=summary, findings=findings,
                               limitations=default_limitations(bundle, plan, llm=False), method="deterministic")


def default_limitations(bundle: DiscoveryBundle, plan: SearchPlan, *, llm: bool) -> list[str]:
    missing_abstracts = sum(1 for p in bundle.papers if not p.abstract)
    lims = [
        f"Coverage is a bounded sample: at most {plan.max_papers} works per OpenAlex query and {plan.max_repos} repositories "
        "per GitHub query, ranked by the sources' relevance; important work outside these results is not considered.",
        "Topic links come from source labels and literal controlled-vocabulary matches; synonyms outside the alias map are missed "
        "and shared topics indicate thematic overlap only.",
        "Explicit links are only detected when a README or paper record literally contains an arXiv id, DOI or repository URL.",
    ]
    if missing_abstracts:
        lims.append(f"{missing_abstracts} retrieved paper(s) have no abstract in OpenAlex, which limits topic extraction for them.")
    if bundle.warnings:
        lims.append(f"{len(bundle.warnings)} source request(s) failed or were rate-limited during discovery (see run log).")
    if not llm:
        lims.append("No LLM is configured: this answer was assembled deterministically from graph evidence (no free-text reasoning).")
    return lims


# ------------------------------------------------------------------------------ agent
class Synthesizer:
    def __init__(self, provider: LLMProvider | None = None) -> None:
        self.provider = provider

    def synthesize(self, question: str, plan: SearchPlan, bundle: DiscoveryBundle, analysis: AnalysisResult,
                   recall: MemoryRecall) -> tuple[InvestigationAnswer, EvidencePack]:
        pack = build_evidence_pack(bundle, analysis, recall)
        if self.provider is not None:
            try:
                raw = self.provider.complete_json(
                    SYNTHESIS_SYSTEM,
                    synthesis_user_prompt(question, plan.model_dump(include={"main_topic", "focus_topic_names", "search_terms"}),
                                          pack.for_prompt(), analysis.summary()),
                    ANSWER_SCHEMA,
                )
                parsed = _LLMAnswer.model_validate(raw)
                answer = InvestigationAnswer(summary=parsed.summary, findings=parsed.findings,
                                             limitations=parsed.limitations or default_limitations(bundle, plan, llm=True),
                                             method=f"llm:{self.provider.name}:{self.provider.model}")
                validated = validate_answer(answer, pack)
                if validated.findings:
                    return validated, pack
                fallback_reason = "LLM output had no validly cited findings"
            except (LLMError, ValidationError) as exc:
                fallback_reason = f"LLM synthesis unavailable: {str(exc).splitlines()[0][:160]}"
            answer = deterministic_answer(question, plan, bundle, analysis, recall, pack)
            answer = answer.model_copy(update={"method": "deterministic (LLM fallback)",
                                               "validation": {"fallback_reason": fallback_reason}})
            return validate_answer(answer, pack), pack
        answer = deterministic_answer(question, plan, bundle, analysis, recall, pack)
        return validate_answer(answer, pack), pack
