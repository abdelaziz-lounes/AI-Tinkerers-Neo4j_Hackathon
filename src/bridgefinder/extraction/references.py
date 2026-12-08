"""Extraction of *explicit* cross-references from source text.

Only literal identifiers are extracted (arXiv ids, DOIs, github.com/<owner>/<repo>
URLs). Nothing here guesses: a reference exists only if it is written in the text.
"""

from __future__ import annotations

import re

from .entities import Reference

ARXIV_PATTERNS = [
    re.compile(r"arxiv\.org/(?:abs|pdf|html)/(\d{4}\.\d{4,5})(?:v\d+)?", re.I),
    re.compile(r"\barxiv[:\s]\s?(\d{4}\.\d{4,5})(?:v\d+)?", re.I),
    re.compile(r"10\.48550/arxiv\.(\d{4}\.\d{4,5})", re.I),
]
DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>\)\]\}`|,;]+)", re.I)
GITHUB_PATTERN = re.compile(r"github\.com/([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))/([A-Za-z0-9_.-]{1,100})", re.I)

# github.com/<x>/... paths that are not repositories
GITHUB_NON_REPO_OWNERS = {
    "features", "orgs", "sponsors", "topics", "marketplace", "settings", "login", "about",
    "pricing", "explore", "collections", "trending", "apps", "site", "contact", "security",
    "enterprise", "readme", "customer-stories", "users", "search", "notifications",
}
GITHUB_NON_REPO_NAMES = {"issues", "pulls", "wiki", "discussions", "releases", "actions"}


def _context(text: str, start: int, end: int, width: int = 90) -> str:
    left = max(0, start - width)
    right = min(len(text), end + width)
    snippet = text[left:right].replace("\n", " ")
    return ("…" if left > 0 else "") + " ".join(snippet.split()) + ("…" if right < len(text) else "")


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    doi = doi.strip()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.I)
    doi = doi.rstrip(".,;:)]}")
    return doi.lower() or None


def arxiv_id_from(doi: str | None = None, url: str | None = None) -> str | None:
    for candidate in (doi or "", url or ""):
        for pat in ARXIV_PATTERNS:
            m = pat.search(candidate)
            if m:
                return m.group(1)
    return None


def normalize_repo_name(owner: str, name: str) -> str | None:
    name = re.sub(r"\.git$", "", name.strip().rstrip(".,;:)]}#"))
    owner = owner.strip()
    if not owner or not name or owner.lower() in GITHUB_NON_REPO_OWNERS or name.lower() in GITHUB_NON_REPO_NAMES:
        return None
    if name.startswith("."):
        return None
    return f"{owner}/{name}".lower()


def extract_references(text: str | None, *, kinds: tuple[str, ...] = ("arxiv", "doi", "github_repo")) -> list[Reference]:
    """Find explicit identifiers in ``text``; de-duplicated, order preserved."""
    if not text:
        return []
    found: dict[tuple[str, str], Reference] = {}

    if "arxiv" in kinds:
        for pat in ARXIV_PATTERNS:
            for m in pat.finditer(text):
                key = ("arxiv", m.group(1))
                found.setdefault(key, Reference(kind="arxiv", value=m.group(1), context=_context(text, m.start(), m.end())))
    if "doi" in kinds:
        for m in DOI_PATTERN.finditer(text):
            doi = normalize_doi(m.group(1))
            if not doi or doi.startswith("10.48550/arxiv."):
                continue  # arXiv DOIs are captured as arxiv references
            found.setdefault(("doi", doi), Reference(kind="doi", value=doi, context=_context(text, m.start(), m.end())))
    if "github_repo" in kinds:
        for m in GITHUB_PATTERN.finditer(text):
            full = normalize_repo_name(m.group(1), m.group(2))
            if full:
                found.setdefault(("github_repo", full), Reference(kind="github_repo", value=full, context=_context(text, m.start(), m.end())))
    return list(found.values())
