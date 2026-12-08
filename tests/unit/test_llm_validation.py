"""LLM output validation and provider handling.

The providers are exercised with stand-in client objects (test doubles for the SDK client
interface). No network call is made and nothing here claims a real model answered.
"""

from types import SimpleNamespace

import pytest
from conftest import COGNEE, ZEP, github_items, openalex_works

from bridgefinder.agents.analyst import AnalysisResult, MemoryRecall
from bridgefinder.agents.investigator import DiscoveryBundle, QueryPlanner
from bridgefinder.agents.synthesizer import Finding, InvestigationAnswer, Synthesizer, validate_answer
from bridgefinder.config import load_settings
from bridgefinder.connectors.github import parse_repository
from bridgefinder.connectors.openalex import parse_work
from bridgefinder.llm.prompts import ANSWER_SCHEMA
from bridgefinder.llm.provider import AnthropicProvider, LLMError, get_provider
from bridgefinder.reasoning.evidence import EvidencePack


def _pack() -> EvidencePack:
    pack = EvidencePack()
    pack.add("paper", "Zep", url="https://doi.org/10.48550/arxiv.2501.13956", excerpt="abstract", direct=True, keys=[ZEP])
    pack.add("repository", "topoteretes/cognee", url="https://github.com/topoteretes/cognee", direct=True, keys=["1"])
    pack.add("topic_bridge", "Zep ~ cognee", excerpt="Shared: Agent Memory. Thematic overlap only.", direct=False)
    return pack


def _answer(*findings: Finding, summary: str = "Summary [P1].") -> InvestigationAnswer:
    return InvestigationAnswer(summary=summary, findings=list(findings), method="llm:test")


def test_reference_ids_are_sequential_per_kind():
    pack = _pack()
    assert pack.refs() == {"P1", "R1", "B1"}
    assert pack.ref_for_key("paper", ZEP) == "P1"


def test_unknown_citations_are_removed_and_uncited_findings_dropped():
    pack = _pack()
    out = validate_answer(_answer(
        Finding(title="ok", statement="Zep uses a temporal KG [P1][P9].", basis="direct_evidence", citations=["P1", "X4"]),
        Finding(title="invented", statement="A paper we never retrieved [P7].", basis="direct_evidence", citations=["P7"]),
    ), pack)
    assert [f.title for f in out.findings] == ["ok"]
    assert out.findings[0].citations == ["P1"]
    assert "[P9]" not in out.findings[0].statement
    assert out.validation["findings_dropped_uncited"] == 1
    assert out.validation["invalid_citations_removed"] >= 3


def test_direct_basis_requires_direct_evidence():
    out = validate_answer(_answer(
        Finding(title="bridge", statement="cognee and Zep overlap thematically [B1].", basis="direct_evidence", citations=["B1"]),
    ), _pack())
    assert out.findings[0].basis == "graph_inference"
    assert out.validation["basis_downgraded"] == 1


def test_inline_citations_count_even_if_list_is_empty():
    out = validate_answer(_answer(
        Finding(title="inline", statement="Zep [P1] and cognee [R1].", basis="direct_evidence", citations=[]),
    ), _pack())
    assert out.findings[0].citations == ["P1", "R1"]


def test_invalid_summary_citations_are_stripped():
    out = validate_answer(_answer(summary="Done [P1][Z3]."), _pack())
    assert out.summary == "Done [P1]."


def test_answer_schema_is_strict():
    assert ANSWER_SCHEMA["additionalProperties"] is False
    item = ANSWER_SCHEMA["properties"]["findings"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == {"title", "statement", "basis", "citations", "confidence"}


# ------------------------------------------------------------------ synthesizer
class _Provider:
    name, model = "stub", "stub-model"

    def __init__(self, result=None, error: Exception | None = None):
        self.result, self.error, self.calls = result, error, []

    def complete_json(self, system, user, schema, *, max_tokens=16000):
        self.calls.append((system, user, schema))
        if self.error:
            raise self.error
        return self.result


def _inputs():
    plan = QueryPlanner().plan("How can knowledge graphs give AI agents persistent memory?")
    bundle = DiscoveryBundle(papers=[parse_work(openalex_works()[ZEP])],
                             repos=[parse_repository(github_items()[COGNEE])])
    analysis = AnalysisResult(inv_id="inv_test", paper_ids=bundle.paper_ids(), repo_ids=bundle.repo_ids())
    return plan, bundle, analysis, MemoryRecall()


def test_synthesizer_validates_llm_output():
    provider = _Provider({"summary": "Zep [P1] vs cognee [R1].", "limitations": ["small sample"], "findings": [
        {"title": "Zep", "statement": "Zep models memory as a temporal KG [P1].", "basis": "direct_evidence",
         "citations": ["P1"], "confidence": "high"},
        {"title": "fake", "statement": "Graphiti implements Zep [L5].", "basis": "direct_evidence",
         "citations": ["L5"], "confidence": "high"},
    ]})
    answer, pack = Synthesizer(provider).synthesize("q", *_inputs())
    assert answer.method == "llm:stub:stub-model"
    assert [f.title for f in answer.findings] == ["Zep"]
    assert provider.calls and '"ref": "P1"' in provider.calls[0][1]  # evidence pack is in the prompt


def test_llm_error_falls_back_to_labelled_deterministic_answer():
    answer, _ = Synthesizer(_Provider(error=LLMError("rate limited"))).synthesize("q", *_inputs())
    assert answer.method == "deterministic (LLM fallback)"
    assert "rate limited" in answer.validation["fallback_reason"]
    assert answer.findings and all(f.citations for f in answer.findings)


def test_schema_invalid_llm_output_falls_back():
    answer, _ = Synthesizer(_Provider({"summary": "x", "findings": [{"title": "no basis"}]})).synthesize("q", *_inputs())
    assert answer.method == "deterministic (LLM fallback)"


def test_no_provider_is_deterministic_and_says_so():
    answer, _ = Synthesizer(None).synthesize("q", *_inputs())
    assert answer.method == "deterministic"
    assert any("No LLM is configured" in lim for lim in answer.limitations)


# --------------------------------------------------------------------- providers
def test_provider_selection_without_credentials(monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert get_provider(load_settings(llm_provider="auto")).provider is None
    assert get_provider(load_settings(llm_provider="none")).provider is None


def test_openai_requires_a_configured_model(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-real-key")
    status = get_provider(load_settings(llm_provider="auto", openai_model=None))
    assert status.provider is None and "BRIDGEFINDER_OPENAI_MODEL" in status.detail


class _Client:
    def __init__(self, response):
        self.kwargs = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))
        self._response = response

    def _create(self, **kwargs):
        self.kwargs = kwargs
        return self._response


def _response(text: str, stop_reason: str = "end_turn"):
    return SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)])


def test_anthropic_provider_requests_structured_output():
    pytest.importorskip("anthropic")
    client = _Client(_response('{"summary": "s", "findings": [], "limitations": []}'))
    out = AnthropicProvider("claude-opus-5-5", client=client).complete_json("sys", "user", ANSWER_SCHEMA)
    assert out["summary"] == "s"
    assert client.kwargs["model"] == "claude-opus-5-5"
    assert client.kwargs["output_config"]["format"] == {"type": "json_schema", "schema": ANSWER_SCHEMA}
    assert client.kwargs["messages"] == [{"role": "user", "content": "user"}]


@pytest.mark.parametrize("response,message", [
    (_response("{}", stop_reason="refusal"), "declined"),
    (_response("{}", stop_reason="max_tokens"), "truncated"),
    (_response("not json"), "invalid JSON"),
])
def test_anthropic_provider_rejects_unusable_responses(response, message):
    pytest.importorskip("anthropic")
    with pytest.raises(LLMError, match=message):
        AnthropicProvider("claude-opus-5-5", client=_Client(response)).complete_json("s", "u", ANSWER_SCHEMA)
