"""GitHub repository / README parsing against real recorded responses."""

from conftest import COGNEE, TORTOISE, github_items, readme

from bridgefinder.connectors.github import enrich_with_readme, parse_repository, readme_excerpt, relevance_score
from bridgefinder.snapshot import trim_repo


def test_parse_real_repository():
    raw = github_items()[COGNEE]
    repo = parse_repository(raw)
    assert repo is not None
    assert repo.github_id == raw["id"] and isinstance(repo.github_id, int)
    assert repo.full_name.lower() == COGNEE
    assert repo.url == raw["html_url"]
    assert repo.stars == raw["stargazers_count"] > 0
    assert repo.owner.github_id == raw["owner"]["id"] and repo.owner.login == raw["owner"]["login"]
    assert repo.role == "search_result"


def test_github_topics_are_normalized_with_provenance():
    repo = parse_repository(github_items()[COGNEE])
    by_id = {t.canonical_id: t for t in repo.topics}
    assert "agent-memory" in by_id
    assert by_id["agent-memory"].source in {"github_topic", "text_vocabulary"}
    labelled = [t for t in repo.topics if t.source == "github_topic"]
    assert labelled and all(t.method in {"source_label", "alias_map", "normalized_label"} for t in labelled)


def test_unusable_records_are_rejected():
    raw = github_items()[COGNEE]
    assert parse_repository({**raw, "id": None}) is None
    assert parse_repository({**raw, "owner": {}}) is None
    assert parse_repository({}) is None


def test_readme_excerpt_strips_markup():
    md = (
        "# Title\n\n[![build](https://x/badge.svg)](https://x)\n\n<p align='center'><img src='logo.png'></p>\n\n"
        "```bash\npip install thing\n```\n\n"
        "This library gives agents a persistent memory backed by a [knowledge graph](https://example.org) so they can recall facts.\n"
    )
    out = readme_excerpt(md)
    assert out.startswith("This library gives agents a persistent memory backed by a knowledge graph")
    assert "![" not in out and "<img" not in out and "pip install" not in out


def test_readme_excerpt_is_bounded_on_real_readme():
    out = readme_excerpt(readme(TORTOISE))
    assert 0 < len(out) <= 701


def test_readme_arxiv_reference_is_extracted_with_context():
    repo = enrich_with_readme(parse_repository(github_items()[TORTOISE], role="paper_reference"), readme(TORTOISE))
    arxiv = [r for r in repo.readme_refs if r.kind == "arxiv"]
    assert any(r.value == "2501.13956" for r in arxiv)
    ref = next(r for r in arxiv if r.value == "2501.13956")
    assert "2501.13956" in ref.context
    assert repo.readme_excerpt


def test_readme_topics_are_downweighted():
    base = parse_repository(github_items()[TORTOISE])
    enriched = enrich_with_readme(base, readme(TORTOISE))
    readme_only = [t for t in enriched.topics if t.canonical_id not in {b.canonical_id for b in base.topics}]
    assert readme_only, "README should contribute topics"
    assert all(t.confidence <= 0.7 for t in readme_only)  # 0.8 title / 0.65 text match, minus 0.1


def test_missing_readme_leaves_record_unchanged():
    base = parse_repository(github_items()[COGNEE])
    assert enrich_with_readme(base, None) == base


def test_relevance_uses_terms_topics_and_stars():
    repo = parse_repository(github_items()[COGNEE])
    assert relevance_score(repo, ["memory"], {"agent-memory"}) > relevance_score(repo, ["quantum"], {"robotics"})


def test_trimming_preserves_parse_results():
    for name, raw in list(github_items().items())[:20]:
        noisy = {**raw, "forks_url": "https://api.github.com/x", "license": {"key": "mit"},
                 "owner": {**raw["owner"], "avatar_url": "https://x", "gists_url": "https://y"}}
        a, b = parse_repository(noisy), parse_repository(trim_repo(noisy))
        assert a.model_dump(exclude={"retrieved_at"}) == b.model_dump(exclude={"retrieved_at"}), name
