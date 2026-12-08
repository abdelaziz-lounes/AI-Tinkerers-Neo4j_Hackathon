"""Shared test fixtures.

``tests/fixtures/snapshot`` holds *real* OpenAlex and GitHub REST responses recorded by
``scripts/record_snapshot.py`` (trimmed to the fields BridgeFinder reads; see its MANIFEST.json).
Unit tests parse those payloads; integration tests replay them through the normal connectors in
offline mode against a temporary Relate store. Nothing here touches ``data/bridgefinder.rl``.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pytest

from bridgefinder.config import load_settings
from bridgefinder.graph.connection import GraphStore
from bridgefinder.graph.schema import ensure_schema

FIXTURES = Path(__file__).parent / "fixtures"
SNAPSHOT = FIXTURES / "snapshot"


@lru_cache(maxsize=None)
def manifest() -> dict:
    return json.loads((SNAPSHOT / "MANIFEST.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _entries(source: str) -> tuple[dict, ...]:
    return tuple(json.loads(p.read_text(encoding="utf-8")) for p in sorted((SNAPSHOT / source).glob("*.json")))


def openalex_works() -> dict[str, dict]:
    """Every recorded OpenAlex work, keyed by short id (W...)."""
    works: dict[str, dict] = {}
    for e in _entries("openalex"):
        for w in (e["data"] or {}).get("results", []):
            works[w["id"].rsplit("/", 1)[-1]] = w
    return works


def github_items() -> dict[str, dict]:
    """Every recorded GitHub repository object (search items and repo lookups), keyed by lower-case full name."""
    items: dict[str, dict] = {}
    for e in _entries("github"):
        data = e["data"]
        if isinstance(data, dict) and "items" in data:
            for i in data["items"]:
                items[i["full_name"].lower()] = i
        elif isinstance(data, dict) and data.get("full_name"):
            items[data["full_name"].lower()] = data
    return items


def readme(full_name: str) -> str:
    """Recorded raw README for a repository."""
    for e in _entries("github"):
        if isinstance(e["data"], str) and e["url"].lower().endswith(f"/repos/{full_name.lower()}/readme"):
            return e["data"]
    raise KeyError(full_name)


def fixture_settings(tmp_path: Path, name: str = "e2e.rl"):
    """Settings that replay the recorded fixture snapshot (offline) into a temporary store."""
    m = manifest()
    # Hermetic: replay must not depend on the developer's .env credentials or contact email.
    return load_settings(snapshot_dir=SNAPSHOT, offline=True, db_path=tmp_path / name, llm_provider="none",
                         openalex_api_key=None, openalex_email=None, github_token=None, **m["limits"])


@pytest.fixture
def store(tmp_path):
    s = GraphStore(tmp_path / "test.rl")
    ensure_schema(s)
    yield s
    s.close()


ZEP = "W4406840428"           # Zep: A Temporal Knowledge Graph Architecture for Agent Memory (arXiv 2501.13956)
AMEM = "W4407759090"          # A-Mem: Agentic Memory for LLM Agents (abstract links github.com/WujiangXu/A-mem)
LOUVAIN = "W2897249806"       # From Louvain to Leiden (unrelated to agent memory)
TORTOISE = "daniel-ospina/tortoise"   # README cites arXiv 2501.13956
COGNEE = "topoteretes/cognee"         # shares topics with Zep, no explicit reference to it
