"""OpenAlex connector: bounded work search, batched id/DOI lookups, record parsing."""

from __future__ import annotations

import math
import re
from pathlib import Path

from ..extraction.entities import AuthorRecord, InstitutionRecord, PaperRecord, utc_now
from ..extraction.normalization import detect_topics_in_text, merge_topics, normalize_topic_label
from ..extraction.references import arxiv_id_from, extract_references, normalize_doi
from .http import CachedHttpClient

BASE_URL = "https://api.openalex.org"
WORK_FIELDS = (
    "id,doi,title,display_name,publication_year,abstract_inverted_index,authorships,topics,keywords,"
    "referenced_works,cited_by_count,primary_location,ids,type"
)
MAX_FILTER_VALUES = 50
NON_RESEARCH_TYPES = {"paratext", "erratum", "editorial", "retraction", "letter", "peer-review", "supplementary-materials"}
NON_RESEARCH_TITLE = re.compile(r"^\s*(proceedings of|front matter|back matter|table of contents|editorial|preface)\b", re.I)


def reconstruct_abstract(inverted_index: dict | None) -> str | None:
    """OpenAlex ships abstracts as {word: [positions]}; rebuild the plain text."""
    if not inverted_index:
        return None
    slots: dict[int, str] = {}
    for word, positions in inverted_index.items():
        for pos in positions:
            slots[pos] = word
    if not slots:
        return None
    return " ".join(slots[i] for i in sorted(slots))


def short_id(openalex_id: str | None) -> str | None:
    return openalex_id.rsplit("/", 1)[-1] if openalex_id else None


def parse_work(raw: dict, *, role: str = "search_result") -> PaperRecord | None:
    """Turn a raw OpenAlex work into a validated :class:`PaperRecord` (None if unusable)."""
    oid = short_id(raw.get("id"))
    title = (raw.get("title") or raw.get("display_name") or "").strip()
    if not oid or not title:
        return None
    if raw.get("type") in NON_RESEARCH_TYPES or NON_RESEARCH_TITLE.match(title):
        return None  # proceedings front matter, editorials, errata... are not research findings
    abstract = reconstruct_abstract(raw.get("abstract_inverted_index"))
    doi = normalize_doi(raw.get("doi"))
    loc = raw.get("primary_location") or {}
    landing = loc.get("landing_page_url")
    url = f"https://doi.org/{doi}" if doi else (landing or f"https://openalex.org/{oid}")
    venue = ((loc.get("source") or {}).get("display_name")) if loc else None

    authors: list[AuthorRecord] = []
    for a in (raw.get("authorships") or [])[:12]:
        info = a.get("author") or {}
        aid = short_id(info.get("id"))
        if not aid or not info.get("display_name"):
            continue
        insts = []
        for inst in (a.get("institutions") or [])[:3]:
            iid = short_id(inst.get("id"))
            if iid and inst.get("display_name"):
                insts.append(InstitutionRecord(openalex_id=iid, name=inst["display_name"], country=inst.get("country_code")))
        orcid = info.get("orcid")
        authors.append(AuthorRecord(openalex_id=aid, name=info["display_name"],
                                    orcid=orcid.rsplit("/", 1)[-1] if orcid else None,
                                    position=a.get("author_position"), institutions=insts))

    label_topics = []
    for t in (raw.get("topics") or [])[:3]:
        m = normalize_topic_label(t.get("display_name", ""), "openalex_topic", t.get("score"))
        if m:
            label_topics.append(m)
    for k in (raw.get("keywords") or [])[:6]:
        m = normalize_topic_label(k.get("display_name", ""), "openalex_keyword", k.get("score"))
        if m and m.confidence >= 0.3:
            label_topics.append(m)
    text_topics = detect_topics_in_text(abstract, title=title)

    refs = extract_references(" ".join(filter(None, [abstract, landing])), kinds=("github_repo",))
    return PaperRecord(
        openalex_id=oid,
        doi=doi,
        arxiv_id=arxiv_id_from(doi, landing),
        title=title,
        abstract=abstract,
        publication_year=raw.get("publication_year"),
        url=url,
        cited_by_count=raw.get("cited_by_count") or 0,
        venue=venue,
        authors=authors,
        topics=merge_topics(label_topics, text_topics),
        referenced_work_ids=[short_id(w) for w in (raw.get("referenced_works") or [])[:250] if w],
        github_refs=refs,
        role=role,  # type: ignore[arg-type]
        retrieved_at=utc_now(),
    )


def relevance_score(paper: PaperRecord, terms: list[str], focus_topics: set[str], source_rank_prior: float = 0.0) -> float:
    """Transparent ranking: query-term coverage + focus-topic overlap + dampened citations
    + a prior from OpenAlex's own relevance order."""
    text = f"{paper.title} {paper.abstract or ''}".lower()
    title = paper.title.lower()
    term_hits = sum(1.0 + (0.5 if t in title else 0.0) for t in terms if t in text)
    topic_hits = sum(1 for t in paper.topics if t.canonical_id in focus_topics)
    return round(term_hits + 1.5 * topic_hits + 0.9 * math.log10(1 + paper.cited_by_count) + source_rank_prior, 3)


class OpenAlexClient:
    def __init__(self, cache_dir: Path, *, api_key: str | None = None, email: str | None = None,
                 offline: bool = False, timeout: float = 25.0, http: CachedHttpClient | None = None) -> None:
        self.http = http or CachedHttpClient("openalex", cache_dir, timeout=timeout, offline=offline)
        self._auth: dict[str, str] = {}
        if api_key:
            self._auth["api_key"] = api_key
        if email:
            self._auth["mailto"] = email

    def _params(self, **params) -> dict:
        params.setdefault("select", WORK_FIELDS)
        return {**params, **self._auth}

    def search_works(self, query: str, *, limit: int = 12, precise: bool = True) -> list[dict]:
        """One bounded page of works. ``precise`` searches title+abstract; otherwise full text."""
        per_page = max(1, min(limit, 25))
        if precise:
            params = self._params(filter=f"title_and_abstract.search:{query}", per_page=per_page)
        else:
            params = self._params(search=query, per_page=per_page)
        res = self.http.get(f"{BASE_URL}/works", params)
        return list((res.data or {}).get("results", []))[:per_page]

    def get_works_by_ids(self, ids: list[str]) -> list[dict]:
        out: list[dict] = []
        clean = [short_id(i) for i in ids if i]
        for i in range(0, len(clean), MAX_FILTER_VALUES):
            chunk = clean[i:i + MAX_FILTER_VALUES]
            res = self.http.get(f"{BASE_URL}/works", self._params(filter="openalex:" + "|".join(chunk), per_page=len(chunk)))
            out.extend((res.data or {}).get("results", []))
        return out

    def get_works_by_dois(self, dois: list[str]) -> list[dict]:
        out: list[dict] = []
        clean = [d for d in (normalize_doi(x) for x in dois) if d]
        for i in range(0, len(clean), MAX_FILTER_VALUES):
            chunk = clean[i:i + MAX_FILTER_VALUES]
            res = self.http.get(f"{BASE_URL}/works", self._params(filter="doi:" + "|".join(chunk), per_page=len(chunk)))
            out.extend((res.data or {}).get("results", []))
        return out
