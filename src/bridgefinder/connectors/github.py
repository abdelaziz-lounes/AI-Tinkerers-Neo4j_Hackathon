"""GitHub REST connector: bounded repository search, README retrieval, record parsing."""

from __future__ import annotations

import math
import re
from pathlib import Path

from ..extraction.entities import AccountRecord, RepositoryRecord, utc_now
from ..extraction.normalization import detect_topics_in_text, merge_topics, normalize_topic_label
from ..extraction.references import extract_references
from .http import CachedHttpClient

API = "https://api.github.com"


def parse_repository(raw: dict, *, role: str = "search_result") -> RepositoryRecord | None:
    if not raw or raw.get("id") is None or not raw.get("full_name"):
        return None
    owner = raw.get("owner") or {}
    if owner.get("id") is None:
        return None
    topics = []
    for label in raw.get("topics") or []:
        m = normalize_topic_label(label, "github_topic")
        if m:
            topics.append(m)
    text_topics = detect_topics_in_text(raw.get("description"), title=raw.get("name"))
    return RepositoryRecord(
        github_id=int(raw["id"]),
        full_name=raw["full_name"],
        description=(raw.get("description") or None),
        url=raw.get("html_url") or f"https://github.com/{raw['full_name']}",
        homepage=raw.get("homepage") or None,
        language=raw.get("language"),
        stars=int(raw.get("stargazers_count") or 0),
        updated_at=raw.get("updated_at"),
        pushed_at=raw.get("pushed_at"),
        github_topics=list(raw.get("topics") or []),
        owner=AccountRecord(github_id=int(owner["id"]), login=owner.get("login", ""),
                            account_type=owner.get("type") or "User", url=owner.get("html_url")),
        topics=merge_topics(topics, text_topics),
        role=role,  # type: ignore[arg-type]
        retrieved_at=utc_now(),
    )


_BADGE = re.compile(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)|!\[[^\]]*\]\([^)]*\)")
_HTML = re.compile(r"<[^>]+>")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_CODE = re.compile(r"```.*?```", re.S)


def readme_excerpt(markdown: str, max_chars: int = 700) -> str:
    """First meaningful prose of a README (badges, HTML, code blocks and headings removed)."""
    text = _CODE.sub(" ", markdown)
    text = _BADGE.sub(" ", text)
    text = _HTML.sub(" ", text)
    text = _LINK.sub(r"\1", text)
    paragraphs = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip() and not ln.strip().startswith(("#", "|", "---", "==="))]
        para = " ".join(lines).strip(" -*>")
        if len(para) >= 60 and not para.lower().startswith(("table of contents", "license", "install")):
            paragraphs.append(para)
        if sum(len(p) for p in paragraphs) >= max_chars:
            break
    out = " ".join(paragraphs)
    return (out[:max_chars].rsplit(" ", 1)[0] + "…") if len(out) > max_chars else out


def enrich_with_readme(repo: RepositoryRecord, markdown: str | None) -> RepositoryRecord:
    """Attach README excerpt, README-detected topics and explicit paper references."""
    if not markdown:
        return repo
    excerpt = readme_excerpt(markdown)
    refs = extract_references(markdown[:60000], kinds=("arxiv", "doi"))[:15]
    readme_topics = [t.model_copy(update={"confidence": round(t.confidence - 0.1, 2)})
                     for t in detect_topics_in_text(markdown[:8000], max_topics=8)]
    return repo.model_copy(update={
        "readme_excerpt": excerpt or None,
        "readme_refs": refs,
        "topics": merge_topics(repo.topics, readme_topics),
    })


def relevance_score(repo: RepositoryRecord, terms: list[str], focus_topics: set[str]) -> float:
    text = " ".join([repo.full_name, repo.description or "", " ".join(repo.github_topics), repo.readme_excerpt or ""]).lower()
    term_hits = sum(1 for t in terms if t in text)
    topic_hits = sum(1 for t in repo.topics if t.canonical_id in focus_topics)
    return round(term_hits + 1.5 * topic_hits + 0.5 * math.log10(1 + repo.stars), 3)


class GitHubClient:
    def __init__(self, cache_dir: Path, *, token: str | None = None, offline: bool = False,
                 timeout: float = 25.0, http: CachedHttpClient | None = None) -> None:
        headers = {"X-GitHub-Api-Version": "2022-11-28"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.authenticated = bool(token)
        self.http = http or CachedHttpClient("github", cache_dir, timeout=timeout, offline=offline, default_headers=headers)

    def search_repositories(self, query: str, *, limit: int = 12) -> list[dict]:
        per_page = max(1, min(limit, 30))
        res = self.http.get(f"{API}/search/repositories",
                            {"q": f"{query} fork:false archived:false", "per_page": per_page},
                            accept="application/vnd.github+json")
        return list((res.data or {}).get("items", []))[:per_page]

    def search_repositories_citing(self, arxiv_id: str, *, limit: int = 3) -> list[dict]:
        """Repositories whose README contains the arXiv id (candidates only: the README is
        fetched afterwards and a link is created only if the identifier is literally present)."""
        res = self.http.get(f"{API}/search/repositories",
                            {"q": f'"{arxiv_id}" in:readme fork:false', "per_page": max(1, min(limit, 10)),
                             "sort": "stars", "order": "desc"},
                            accept="application/vnd.github+json")
        return list((res.data or {}).get("items", []))[:limit]

    def get_repository(self, full_name: str) -> dict | None:
        res = self.http.get(f"{API}/repos/{full_name}", accept="application/vnd.github+json", allow_404=True)
        return res.data

    def get_readme(self, full_name: str) -> str | None:
        res = self.http.get(f"{API}/repos/{full_name}/readme", accept="application/vnd.github.raw+json",
                            as_text=True, allow_404=True)
        return res.data
