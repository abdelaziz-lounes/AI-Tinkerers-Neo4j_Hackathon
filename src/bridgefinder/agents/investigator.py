"""Investigator agent: query understanding and bounded source discovery.

Discovery is deliberately bounded: at most two search queries per source, a fixed number of
results, READMEs for the top repositories only, and a capped number of reference lookups.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from ..connectors.github import GitHubClient, enrich_with_readme, parse_repository
from ..connectors.github import relevance_score as repo_relevance
from ..connectors.http import ConnectorError
from ..connectors.openalex import OpenAlexClient, parse_work
from ..connectors.openalex import relevance_score as paper_relevance
from ..extraction.entities import PaperRecord, RepositoryRecord, SearchPlan
from ..llm.prompts import PLANNING_SCHEMA, PLANNING_SYSTEM, planning_user_prompt
from ..llm.provider import LLMError, LLMProvider
from ..extraction.normalization import (
    detect_topics_in_text,
    extract_keywords,
    get_controlled_topic,
    singularize,
)

Progress = Callable[[str, str], None]


def _noop(stage: str, message: str) -> None:
    pass


def _dedupe_words(words: list[str]) -> list[str]:
    out: list[str] = []
    for w in words:
        if w and w not in out:
            out.append(w)
    return out


_NOT_QUERY_CHARS = re.compile(r"[^\w\s-]")
_OPERATORS = {"AND", "OR", "NOT"}


def _clean_phrase(text: object, max_words: int, max_chars: int = 90) -> str:
    """Plain search words only: no quotes, operators, qualifiers or punctuation."""
    words = [w for w in _NOT_QUERY_CHARS.sub(" ", str(text or "")).split() if w not in _OPERATORS]
    return " ".join(words[:max_words])[:max_chars].strip(" -")


def _clean_list(items: object, max_items: int, max_words: int) -> list[str]:
    out: list[str] = []
    for item in items if isinstance(items, list) else []:
        phrase = _clean_phrase(item, max_words)
        if phrase and phrase.lower() not in {o.lower() for o in out}:
            out.append(phrase)
        if len(out) == max_items:
            break
    return out


def apply_llm_plan(base: SearchPlan, raw: object, label: str) -> SearchPlan:
    """Put validated, bounded LLM research directions and queries on top of the rule-based plan.

    Focus topics stay rule-based (they drive memory recall); the LLM only proposes searches.
    Raises LLMError when the output is unusable, so the caller keeps the rule-based plan.
    """
    if not isinstance(raw, dict):
        raise LLMError("planner output is not a JSON object")
    directions = _clean_list(raw.get("research_directions"), 4, 10)
    openalex = _clean_list(raw.get("openalex_queries"), 2, 8)  # discovery runs at most two searches per source
    github = _clean_list(raw.get("github_queries"), 2, 5)
    if not openalex:
        raise LLMError("planner returned no usable OpenAlex query")
    text = " ".join(directions + openalex + github)
    acronyms = {a.lower() for a in re.findall(r"\b[A-Z][A-Za-z]?[A-Z]\b", text)}
    terms = _dedupe_words(base.search_terms + extract_keywords(text, max_terms=12, keep_short=acronyms))
    return base.model_copy(update={
        "main_topic": _clean_phrase(raw.get("main_topic"), 8) or base.main_topic,
        "research_directions": directions,
        "openalex_queries": openalex,
        "github_queries": github or base.github_queries,
        "search_terms": terms[:14],
        "method": f"LLM research directions ({label}) + controlled vocabulary",
    })


class QueryPlanner:
    """Query understanding: controlled-vocabulary topics + salient keywords, optionally extended by an LLM
    that proposes research directions and searches (validated, bounded, with a rule-based fallback)."""

    def __init__(self, max_papers: int = 12, max_repos: int = 12, llm: LLMProvider | None = None) -> None:
        self.max_papers = max_papers
        self.max_repos = max_repos
        self.llm = llm

    def plan(self, question: str) -> SearchPlan:
        base = self.rule_plan(question)
        if self.llm is None:
            return base
        label = f"{self.llm.name}:{self.llm.model}"
        try:
            raw = self.llm.complete_json(PLANNING_SYSTEM, planning_user_prompt(base.question, base.focus_topic_names,
                                                                                 base.search_terms),
                                         PLANNING_SCHEMA, max_tokens=8000)
            return apply_llm_plan(base, raw, label)
        except LLMError as exc:
            return base.model_copy(update={"method": f"{base.method}; LLM planning ({label}) unavailable: {exc}"})

    def rule_plan(self, question: str) -> SearchPlan:
        question = " ".join(question.split())
        mentions = detect_topics_in_text(question, max_topics=8)
        lowered = question.lower()
        mentions.sort(key=lambda m: (m.generic, lowered.find(m.raw_label.lower()) if m.raw_label.lower() in lowered else 999))
        specific = [m for m in mentions if not m.generic]
        focus = (specific or mentions)[:4]
        # Short acronyms (AI, RL, IoT) matter in free-form questions; skip those a detected topic already covers.
        covered_words = " ".join(m.raw_label.lower() for m in mentions).split()
        acronyms = {a.lower() for a in re.findall(r"\b[A-Z][A-Za-z]?[A-Z]\b", question)}
        keywords = extract_keywords(question, keep_short={a for a in acronyms if a not in covered_words})

        phrases = []
        for m in focus:
            ct = get_controlled_topic(m.canonical_id)
            phrases.append((ct.aliases[0] if ct and ct.aliases else m.name).lower())

        if phrases:
            covered = {singularize(w) for p in phrases for w in p.split()}
            extra = [k for k in keywords if singularize(k) not in covered and k not in covered][:2]
            # One topic alone is too broad a search: pair it with the question's own leading terms.
            core_parts = phrases[:2] if len(phrases) > 1 else phrases[:1] + extra
            core = " ".join(_dedupe_words(" ".join(core_parts).split()))
            broad = " ".join(_dedupe_words(" ".join(phrases[:3] + extra).split())[:7])
            gh_core = " ".join(_dedupe_words(" ".join(core_parts).split())[:5])
            second = phrases[1].split()[-1] if len(phrases) > 1 else (extra[0] if extra else "")
            gh_topic = f"topic:{focus[0].canonical_id} {second}"
            main_topic = " + ".join(m.name for m in focus[:3])
        else:
            core = " ".join(keywords[:4]) or question[:80]
            broad = " ".join(keywords[:6]) or question[:80]
            gh_core = " ".join(keywords[:3]) or question[:60]
            # the question's last terms usually name the target domain ("... of urban heating")
            gh_topic = " ".join(keywords[-2:] if len(keywords) > 3 else keywords[:2])
            main_topic = " ".join(keywords[:4]) or question[:60]

        terms = _dedupe_words([w for p in phrases for w in p.split() if len(w) > 2] + keywords)
        return SearchPlan(
            question=question,
            main_topic=main_topic,
            focus_topics=[m.canonical_id for m in focus],
            focus_topic_names=[m.name for m in focus],
            search_terms=terms[:10],
            openalex_queries=_dedupe_words([core, broad]),
            github_queries=_dedupe_words([gh_core, gh_topic.strip()]),
            max_papers=self.max_papers,
            max_repos=self.max_repos,
            method="deterministic (controlled vocabulary + keyword extraction)",
        )


@dataclass
class DiscoveryBundle:
    papers: list[PaperRecord] = field(default_factory=list)
    repos: list[RepositoryRecord] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    counts: dict = field(default_factory=dict)

    def paper_ids(self) -> list[str]:
        return [p.openalex_id for p in self.papers]

    def repo_ids(self) -> list[int]:
        return [r.github_id for r in self.repos]


class SourceDiscoverer:
    def __init__(self, openalex: OpenAlexClient, github: GitHubClient, *, max_readmes: int = 10,
                 max_reference_lookups: int = 10, max_citing_searches: int = 3) -> None:
        self.openalex = openalex
        self.github = github
        self.max_readmes = max_readmes
        self.max_reference_lookups = max_reference_lookups
        self.max_citing_searches = max_citing_searches

    # ------------------------------------------------------------------ papers
    def _search_papers(self, plan: SearchPlan, bundle: DiscoveryBundle, progress: Progress) -> list[PaperRecord]:
        found: dict[str, PaperRecord] = {}
        prior: dict[str, float] = {}
        for i, query in enumerate(plan.openalex_queries[:2]):
            try:
                raws = self.openalex.search_works(query, limit=plan.max_papers, precise=(i == 0))
            except ConnectorError as exc:
                bundle.warnings.append(f"OpenAlex search failed for '{query}': {exc}")
                continue
            parsed = [p for p in (parse_work(r) for r in raws) if p]
            bundle.log.append(f"OpenAlex {'title/abstract' if i == 0 else 'full-text'} search '{query}': {len(parsed)} works")
            progress("discover", f"OpenAlex: {len(parsed)} works for '{query}'")
            weight = 2.0 if i == 0 else 1.0
            for idx, p in enumerate(parsed):
                found.setdefault(p.openalex_id, p)
                prior[p.openalex_id] = max(prior.get(p.openalex_id, 0.0), weight * (1 - idx / max(len(parsed), 1)))
        focus = set(plan.focus_topics)

        def score(p: PaperRecord) -> float:
            return paper_relevance(p, plan.search_terms, focus, prior.get(p.openalex_id, 0.0))

        ranked = sorted(found.values(), key=score, reverse=True)
        return [p.model_copy(update={"relevance": score(p)}) for p in ranked[: plan.max_papers]]

    # ------------------------------------------------------------------- repos
    def _search_repos(self, plan: SearchPlan, bundle: DiscoveryBundle, progress: Progress) -> list[RepositoryRecord]:
        found: dict[int, RepositoryRecord] = {}
        for query in plan.github_queries[:2]:
            try:
                items = self.github.search_repositories(query, limit=plan.max_repos)
            except ConnectorError as exc:
                bundle.warnings.append(f"GitHub search failed for '{query}': {exc}")
                continue
            parsed = [r for r in (parse_repository(i) for i in items) if r]
            bundle.log.append(f"GitHub search '{query}': {len(parsed)} repositories")
            progress("discover", f"GitHub: {len(parsed)} repositories for '{query}'")
            for r in parsed:
                found.setdefault(r.github_id, r)
        focus = set(plan.focus_topics)
        ranked = sorted(found.values(), key=lambda r: repo_relevance(r, plan.search_terms, focus), reverse=True)[: plan.max_repos]
        enriched = []
        for idx, repo in enumerate(ranked):
            if idx < self.max_readmes:
                try:
                    repo = enrich_with_readme(repo, self.github.get_readme(repo.full_name))
                except ConnectorError as exc:
                    bundle.warnings.append(f"README unavailable for {repo.full_name}: {exc}")
            enriched.append(repo.model_copy(update={"relevance": repo_relevance(repo, plan.search_terms, focus)}))
        progress("discover", f"GitHub: READMEs read for {min(len(ranked), self.max_readmes)} repositories")
        return sorted(enriched, key=lambda r: r.relevance, reverse=True)

    # ------------------------------------------------------- explicit bridges
    def _repos_citing_papers(self, papers: list[PaperRecord], known: dict[int, RepositoryRecord],
                             bundle: DiscoveryBundle, progress: Progress) -> list[RepositoryRecord]:
        """For top papers with an arXiv id, find repositories whose README cites it, and keep
        only those whose README literally contains the identifier."""
        added: list[RepositoryRecord] = []
        candidates = [p for p in papers if p.arxiv_id and p.role == "search_result"][: self.max_citing_searches]
        for paper in candidates:
            try:
                items = self.github.search_repositories_citing(paper.arxiv_id, limit=3)
            except ConnectorError as exc:
                bundle.warnings.append(f"GitHub README-citation search failed for arXiv {paper.arxiv_id}: {exc}")
                continue
            verified = 0
            for item in items:
                repo = parse_repository(item, role="paper_reference")
                if not repo or repo.github_id in known:
                    continue
                try:
                    repo = enrich_with_readme(repo, self.github.get_readme(repo.full_name))
                except ConnectorError as exc:
                    bundle.warnings.append(f"README unavailable for {repo.full_name}: {exc}")
                    continue
                if any(ref.kind == "arxiv" and ref.value == paper.arxiv_id for ref in repo.readme_refs):
                    known[repo.github_id] = repo
                    added.append(repo)
                    verified += 1
                if verified >= 2:
                    break
            bundle.log.append(f"README-citation search for arXiv:{paper.arxiv_id}: {verified} verified repositories")
        if added:
            progress("discover", f"GitHub: {len(added)} repositories whose README cites a retrieved paper")
        return added

    def _repos_from_paper_urls(self, papers: list[PaperRecord], known: dict[int, RepositoryRecord],
                               bundle: DiscoveryBundle) -> list[RepositoryRecord]:
        added = []
        names = {ref.value for p in papers for ref in p.github_refs}
        known_names = {r.full_name.lower() for r in known.values()}
        for full_name in sorted(names - known_names)[:4]:
            try:
                raw = self.github.get_repository(full_name)
            except ConnectorError as exc:
                bundle.warnings.append(f"Could not resolve repository {full_name}: {exc}")
                continue
            repo = parse_repository(raw, role="paper_reference") if raw else None
            if repo and repo.github_id not in known:
                try:
                    repo = enrich_with_readme(repo, self.github.get_readme(repo.full_name))
                except ConnectorError:
                    pass
                known[repo.github_id] = repo
                added.append(repo)
        if names:
            bundle.log.append(f"Repository URLs in paper records: {len(names)} found, {len(added)} resolved")
        return added

    def _papers_from_readmes(self, repos: list[RepositoryRecord], known: dict[str, PaperRecord],
                             bundle: DiscoveryBundle, progress: Progress) -> list[PaperRecord]:
        known_arxiv = {p.arxiv_id for p in known.values() if p.arxiv_id}
        known_doi = {p.doi for p in known.values() if p.doi}
        wanted: list[str] = []
        for r in repos:
            for ref in r.readme_refs:
                doi = f"10.48550/arxiv.{ref.value}" if ref.kind == "arxiv" else ref.value
                if (ref.kind == "arxiv" and ref.value in known_arxiv) or (ref.kind == "doi" and ref.value in known_doi):
                    continue
                if doi not in wanted:
                    wanted.append(doi)
        wanted = wanted[: self.max_reference_lookups]
        if not wanted:
            return []
        try:
            raws = self.openalex.get_works_by_dois(wanted)
        except ConnectorError as exc:
            bundle.warnings.append(f"OpenAlex lookup of README references failed: {exc}")
            return []
        added = [p for p in (parse_work(r, role="readme_reference") for r in raws) if p and p.openalex_id not in known]
        for p in added:
            known[p.openalex_id] = p
        bundle.log.append(f"Papers referenced in READMEs: {len(wanted)} looked up, {len(added)} resolved in OpenAlex")
        if added:
            progress("discover", f"OpenAlex: {len(added)} papers resolved from README references")
        return added

    def _foundational_references(self, papers: list[PaperRecord], known: dict[str, PaperRecord],
                                 bundle: DiscoveryBundle, progress: Progress, limit: int = 6) -> list[PaperRecord]:
        counts: dict[str, int] = {}
        for p in papers:
            if p.role != "search_result":
                continue
            for ref in dict.fromkeys(p.referenced_work_ids):  # ordered de-duplication (never iterate a set here:
                counts[ref] = counts.get(ref, 0) + 1          # its order changes per process and so would the request)
        common = [rid for rid, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])) if n >= 2 and rid not in known][:limit]
        if not common:
            return []
        try:
            raws = self.openalex.get_works_by_ids(common)
        except ConnectorError as exc:
            bundle.warnings.append(f"OpenAlex lookup of shared references failed: {exc}")
            return []
        added = [p for p in (parse_work(r, role="cited_reference") for r in raws) if p and p.openalex_id not in known]
        for p in added:
            known[p.openalex_id] = p
        bundle.log.append(f"Shared references (cited by >=2 retrieved papers): {len(added)} added")
        if added:
            progress("discover", f"OpenAlex: {len(added)} foundational papers cited by several results")
        return added

    # -------------------------------------------------------------------- run
    def direct_retrieval(self, plan: SearchPlan, progress: Progress = _noop) -> DiscoveryBundle:
        """Search results only (same queries, same README reads), without following references.
        This is the baseline used by ``scripts/benchmark.py``."""
        bundle = DiscoveryBundle()
        bundle.papers = self._search_papers(plan, bundle, progress)
        bundle.repos = self._search_repos(plan, bundle, progress)
        return bundle

    def discover(self, plan: SearchPlan, progress: Progress = _noop) -> DiscoveryBundle:
        bundle = DiscoveryBundle()
        papers = self._search_papers(plan, bundle, progress)
        repos = self._search_repos(plan, bundle, progress)

        known_repos = {r.github_id: r for r in repos}
        known_papers = {p.openalex_id: p for p in papers}
        repos += self._repos_citing_papers(papers, known_repos, bundle, progress)
        repos += self._repos_from_paper_urls(papers, known_repos, bundle)
        papers += self._papers_from_readmes(repos, known_papers, bundle, progress)
        papers += self._foundational_references(papers, known_papers, bundle, progress)

        bundle.papers, bundle.repos = papers, repos
        bundle.counts = {
            "papers_search": sum(1 for p in papers if p.role == "search_result"),
            "papers_cited_reference": sum(1 for p in papers if p.role == "cited_reference"),
            "papers_readme_reference": sum(1 for p in papers if p.role == "readme_reference"),
            "repos_search": sum(1 for r in repos if r.role == "search_result"),
            "repos_paper_reference": sum(1 for r in repos if r.role == "paper_reference"),
            "readme_refs": sum(len(r.readme_refs) for r in repos),
            "paper_repo_urls": sum(len(p.github_refs) for p in papers),
        }
        return bundle
