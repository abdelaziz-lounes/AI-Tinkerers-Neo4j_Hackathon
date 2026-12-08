"""Explicit identifier extraction: only literal identifiers, never guesses."""

import pytest

from bridgefinder.extraction.references import arxiv_id_from, extract_references, normalize_doi, normalize_repo_name


@pytest.mark.parametrize("text,expected", [
    ("Paper: https://arxiv.org/abs/2501.13956", "2501.13956"),
    ("pdf at arxiv.org/pdf/2310.08560v2", "2310.08560"),
    ("cite as arXiv:2404.16130", "2404.16130"),
    ("doi 10.48550/arXiv.2502.12110", "2502.12110"),
])
def test_arxiv_identifiers(text, expected):
    refs = [r for r in extract_references(text) if r.kind == "arxiv"]
    assert [r.value for r in refs] == [expected]


def test_arxiv_dois_are_not_duplicated_as_doi_refs():
    refs = extract_references("https://doi.org/10.48550/arxiv.2501.13956")
    assert [(r.kind, r.value) for r in refs] == [("arxiv", "2501.13956")]


def test_doi_normalization():
    assert normalize_doi("https://doi.org/10.1145/3586183.3606763") == "10.1145/3586183.3606763"
    assert normalize_doi("10.1109/TNNLS.2021.3070843.") == "10.1109/tnnls.2021.3070843"
    assert normalize_doi(None) is None
    refs = extract_references("See (10.1145/3447772), and also 10.1145/3447772.")
    assert [(r.kind, r.value) for r in refs] == [("doi", "10.1145/3447772")]


def test_github_repository_urls():
    refs = extract_references("Code: https://github.com/WujiangXu/A-mem.git and github.com/getzep/graphiti/issues/12",
                              kinds=("github_repo",))
    assert [r.value for r in refs] == ["wujiangxu/a-mem", "getzep/graphiti"]


@pytest.mark.parametrize("owner,name", [("features", "copilot"), ("sponsors", "someone"), ("orgs", "neo4j"),
                                         ("user", "issues"), ("user", ".github")])
def test_github_non_repository_paths(owner, name):
    assert normalize_repo_name(owner, name) is None


def test_no_identifier_no_reference():
    text = "Zep builds on temporal knowledge graphs, like Graphiti and MemGPT, for agent memory."
    assert extract_references(text) == []


def test_references_are_deduplicated_and_keep_context():
    text = "Based on arXiv:2501.13956. " + "x " * 60 + "See https://arxiv.org/abs/2501.13956 again."
    refs = extract_references(text)
    assert len(refs) == 1 and "2501.13956" in refs[0].context


def test_arxiv_id_from_doi_or_url():
    assert arxiv_id_from("10.48550/arxiv.2501.13956") == "2501.13956"
    assert arxiv_id_from(None, "https://arxiv.org/abs/2404.16130v1") == "2404.16130"
    assert arxiv_id_from("10.1145/3447772", "https://dl.acm.org/doi/10.1145/3447772") is None
