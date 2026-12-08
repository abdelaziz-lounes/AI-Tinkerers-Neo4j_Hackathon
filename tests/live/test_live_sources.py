"""Opt-in checks against the real APIs (``pytest -m live``). They use a fresh temporary cache,
make a handful of small requests, and verify the connectors still parse what the APIs return."""

import pytest

from bridgefinder.config import load_settings
from bridgefinder.connectors.github import GitHubClient, parse_repository
from bridgefinder.connectors.openalex import OpenAlexClient, parse_work

pytestmark = pytest.mark.live


def test_openalex_search_and_lookup(tmp_path):
    s = load_settings()
    client = OpenAlexClient(tmp_path, api_key=s.openalex_api_key, email=s.openalex_email)
    raws = client.search_works("temporal knowledge graph agent memory", limit=3)
    papers = [p for p in (parse_work(r) for r in raws) if p]
    assert papers and all(p.openalex_id.startswith("W") and p.title for p in papers)
    again = client.get_works_by_ids([papers[0].openalex_id])
    assert again and parse_work(again[0]).openalex_id == papers[0].openalex_id


def test_github_search_and_readme(tmp_path):
    client = GitHubClient(tmp_path, token=load_settings().github_token)
    items = client.search_repositories("knowledge graph agent memory", limit=3)
    repos = [r for r in (parse_repository(i) for i in items) if r]
    assert repos and all(r.github_id > 0 and "/" in r.full_name for r in repos)
    assert isinstance(client.get_readme(repos[0].full_name), (str, type(None)))
