"""Tests sans réseau ni clé : synthèse déterministe, chemin LLM simulé, rejet des citations inventées."""
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from bridgefinder import synthesis  # noqa: E402

BR = [{"hops": 2, "verified": True, "chain": [{"id": "W1", "kind": "Work", "name": "Fictif A"},
                                              {"id": "A1", "kind": "Author", "name": "Auteur Fictif"},
                                              {"id": "W2", "kind": "Work", "name": "Fictif B"}]}]


def test_answer_grounded_on_abstracts():
    ab = {"W1": "La chaleur fatale alimente des réseaux urbains. Autre phrase.", "W2": "Valorisation de déchets."}
    t = synthesis.template_summary("q", "d", BR, ab)
    assert "Valorisation de déchets." in t and "Autre phrase" not in t  # extrait, pas reformulé
    seen = {}
    orig = synthesis._post
    try:
        def fake(url, headers, body):
            seen["prompt"] = body["messages"][0]["content"]
            seen["temp"], seen["system"] = body.get("temperature"), body["system"]
            return {"content": [{"type": "text", "text": "Réponse [pont 1]."}]}
        synthesis._post = fake
        r = synthesis.synthesize("Comment réutiliser la chaleur ?", "d", BR, provider="anthropic", api_key="k", abstracts=ab)
        assert r["mode"] == "llm:anthropic"
        assert seen["temp"] == 0 and "AUCUN terme technique" in seen["system"]
        assert "Comment réutiliser la chaleur ?" in seen["prompt"] and "La chaleur fatale alimente" in seen["prompt"]
    finally:
        synthesis._post = orig
    print("OK réponse")


def test_synthesis():
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        os.environ.pop(k, None)
    s = synthesis.synthesize("a", "b", BR)  # pas de clé -> synthèse déterministe
    assert s["mode"] == "template" and "[pont 1]" in s["text"] and "Auteur Fictif" in s["text"]
    assert synthesis.synthesize("a", "b", [], api_key="k")["mode"] == "template"  # rien à résumer
    orig = synthesis._post
    try:
        synthesis._post = lambda *a, **k: {"content": [{"type": "text", "text": "Lien plausible [pont 1], à vérifier."}]}
        ok = synthesis.synthesize("a", "b", BR, provider="anthropic", api_key="k")
        assert ok["mode"] == "llm:anthropic" and "[pont 1]" in ok["text"]
        synthesis._post = lambda *a, **k: {"content": [{"type": "text", "text": "Voir [pont 7]."}]}
        bad = synthesis.synthesize("a", "b", BR, provider="anthropic", api_key="k")
        assert bad["mode"] == "template" and "rejetée" in bad["note"]

        def boom(*a, **k):
            raise OSError("réseau")
        synthesis._post = boom
        down = synthesis.synthesize("a", "b", BR, provider="openai", api_key="secret-key-123")
        assert down["mode"] == "template" and "OSError" in down["note"] and "secret-key-123" not in str(down)
    finally:
        synthesis._post = orig
    print("OK synthèse")


if __name__ == "__main__":
    test_synthesis()
    test_answer_grounded_on_abstracts()
