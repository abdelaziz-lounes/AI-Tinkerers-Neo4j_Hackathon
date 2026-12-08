"""Normalized, validated entity records produced by the connectors.

These are the only shapes that reach graph ingestion: every record carries a stable
external identifier and its source provenance.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, field_validator


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def stable_id(*parts: object) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


TopicSource = Literal["openalex_topic", "openalex_keyword", "github_topic", "text_vocabulary"]
TopicMethod = Literal["source_label", "alias_map", "normalized_label", "vocabulary_match"]


class TopicMention(BaseModel):
    """A normalized topic attached to a paper or repository, with how we know it."""

    canonical_id: str
    name: str
    raw_label: str
    source: TopicSource
    method: TopicMethod
    confidence: float = Field(ge=0.0, le=1.0)
    generic: bool = False
    evidence_excerpt: str | None = None


class InstitutionRecord(BaseModel):
    openalex_id: str
    name: str
    country: str | None = None


class AuthorRecord(BaseModel):
    openalex_id: str
    name: str
    orcid: str | None = None
    position: str | None = None
    institutions: list[InstitutionRecord] = Field(default_factory=list)


class Reference(BaseModel):
    """An explicit pointer found in source text (never inferred)."""

    kind: Literal["arxiv", "doi", "github_repo"]
    value: str
    context: str = ""


class PaperRecord(BaseModel):
    openalex_id: str
    doi: str | None = None
    arxiv_id: str | None = None
    title: str
    abstract: str | None = None
    publication_year: int | None = None
    url: str
    cited_by_count: int = 0
    venue: str | None = None
    authors: list[AuthorRecord] = Field(default_factory=list)
    topics: list[TopicMention] = Field(default_factory=list)
    referenced_work_ids: list[str] = Field(default_factory=list)
    github_refs: list[Reference] = Field(default_factory=list)
    role: Literal["search_result", "cited_reference", "readme_reference"] = "search_result"
    relevance: float = 0.0
    retrieved_at: str = Field(default_factory=utc_now)

    @field_validator("openalex_id")
    @classmethod
    def _short_id(cls, v: str) -> str:
        return v.rsplit("/", 1)[-1]


class AccountRecord(BaseModel):
    github_id: int
    login: str
    account_type: str = "User"
    url: str | None = None


class RepositoryRecord(BaseModel):
    github_id: int
    full_name: str
    description: str | None = None
    url: str
    homepage: str | None = None
    language: str | None = None
    stars: int = 0
    updated_at: str | None = None
    pushed_at: str | None = None
    github_topics: list[str] = Field(default_factory=list)
    owner: AccountRecord
    readme_excerpt: str | None = None
    readme_refs: list[Reference] = Field(default_factory=list)
    topics: list[TopicMention] = Field(default_factory=list)
    role: Literal["search_result", "paper_reference"] = "search_result"
    relevance: float = 0.0
    retrieved_at: str = Field(default_factory=utc_now)


class EvidenceRecord(BaseModel):
    id: str
    source_url: str
    excerpt: str
    evidence_type: Literal[
        "paper_abstract",
        "repository_description",
        "repository_readme",
        "explicit_reference",
        "topic_label",
    ]
    retrieved_at: str = Field(default_factory=utc_now)
    about_kind: Literal["Paper", "Repository"] | None = None
    about_key: str | None = None
    ref_kind: Literal["arxiv", "doi", "github_repo"] | None = None
    ref_value: str | None = None

    @classmethod
    def make(cls, source_url: str, excerpt: str, evidence_type: str, **kw) -> "EvidenceRecord":
        excerpt = " ".join(excerpt.split())[:600]
        ev_id = "ev_" + stable_id(source_url, evidence_type, excerpt, kw.get("ref_kind"), kw.get("ref_value"))
        return cls(id=ev_id, source_url=source_url, excerpt=excerpt, evidence_type=evidence_type, **kw)


class SearchPlan(BaseModel):
    question: str
    main_topic: str
    focus_topics: list[str] = Field(default_factory=list, description="canonical topic ids")
    focus_topic_names: list[str] = Field(default_factory=list)
    search_terms: list[str] = Field(default_factory=list)
    research_directions: list[str] = Field(default_factory=list, description="lines of research the question depends on")
    openalex_queries: list[str] = Field(default_factory=list)
    github_queries: list[str] = Field(default_factory=list)
    max_papers: int = 12
    max_repos: int = 12
    method: str = "deterministic"
