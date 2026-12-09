"""Test sans réseau ni clé : pipeline complet sur données FICTIVES (OpenAlex simulé), mémoire et cas d'erreur."""
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from bridgefinder import investigate as inv  # noqa: E402
from bridgefinder.db import Graph  # noqa: E402

D0 = {"id": "d0", "name": "Sujet fictif", "field": "F0"}
D1 = {"id": "d1", "name": "Voisin un", "field": "F1"}
D2 = {"id": "d2", "name": "Voisin deux", "field": "F2"}


def W(i, domain, authors=(), cites=()):
    return {"id": i, "title": f"Article fictif {i}", "year": 2024, "url": f"https://example.invalid/{i}", "domain": domain,
            "topics": ["T"], "authors": [{"id": a, "name": f"Auteur {a}", "institutions": []} for a in authors], "cites": list(cites)}


def fake_search(query, n=20, domain_id=None):
    if query == "vide":
        return []
    if domain_id is None:
        return [W("S1", D0, ["A_shared"], ["R1", "R2", "R3", "R4"]), W("S2", D0, ["A_x"], ["R1", "R3"]), W("S3", D0, ["A_y"], ["R2"])]
    if domain_id == "d1":
        return [W("N1", D1, ["A_shared"])]            # co-auteur avec S1 : pont à 2 sauts
    return [W("N2", D2, ["A_z"], ["R3"])]             # référence R3 partagée avec S1 et S2 : pont à 2 sauts


def test_pipeline():
    inv.openalex.search = fake_search
    inv.openalex.fetch_domains = lambda ids: {"R1": D1, "R2": D1, "R3": D2, "R4": D2}
    inv.openalex.fetch_abstracts = lambda ids: {i: f"Résumé fictif de {i}. Deuxième phrase." for i in ids}
    inv.openalex.fetch_titles = lambda ids: {i: {"title": f"Référence fictive {i}", "url": ""} for i in ids}
    os.environ.pop("ANTHROPIC_API_KEY", None); os.environ.pop("OPENAI_API_KEY", None)
    g = Graph(":memory:")
    try:
        evs = list(inv.investigate("question fictive", g))
        kinds = [e["type"] for e in evs]
        assert "error" not in kinds and kinds[-1] == "done", kinds
        doms = next(e for e in evs if e["type"] == "domains")
        assert doms["subject"]["name"] == "Sujet fictif" and {n["name"] for n in doms["neighbors"]} == {"Voisin un", "Voisin deux"}
        bridges = [e for e in evs if e["type"] == "bridge"]
        assert {b["domain"] for b in bridges} == {"Voisin un", "Voisin deux"}, bridges
        assert all(b["verified"] and b["hops"] == 2 and b["xp"] == 8 for b in bridges), bridges
        assert any(n["name"] == "Référence fictive R3" for b in bridges for n in b["chain"])  # référence partagée nommée
        assert next(e for e in evs if e["type"] == "summary")["mode"] == "template"
        # mémoire des agents et des conclusions dans le graphe
        assert g.run("MATCH (:Agent)-[:PERFORMED]->(t:AgentTask) RETURN count(t) AS n")[0]["n"] == 5
        assert g.run("MATCH (:AgentTask)-[:DEPENDS_ON]->(:AgentTask) RETURN count(*) AS n")[0]["n"] == 4
        assert g.run("MATCH (:Insight)-[:SUPPORTED_BY]->(:Work) RETURN count(*) AS n")[0]["n"] >= 4
        # mémoire rejouable : l'enquête se relit depuis le graphe (domaines, ponts dans l'ordre, réponse reliée aux ponts)
        back = inv.load_investigation(g, evs[-1]["investigation"])
        assert back["question"] == "question fictive" and back["domains"]["subject"]["id"]
        assert [b["chain"] for b in back["bridges"]] == [b["chain"] for b in bridges]
        summ = next(e for e in evs if e["type"] == "summary")
        assert back["answer"]["text"] == summ["text"] and back["answer"]["mode"] == "template"
        assert g.run("MATCH (:Answer)-[:CITES]->(s:Insight) RETURN count(s) AS n")[0]["n"] >= 1
        assert inv.load_investigation(g, "inconnu") is None
        assert inv.history(g)[0] == {"id": evs[-1]["investigation"], "question": "question fictive", "bridges": len(bridges)}
        # idempotence : une 2e enquête ne duplique pas les articles
        list(inv.investigate("question fictive", g))
        assert g.run("MATCH (w:Work {id:'S1'}) RETURN count(w) AS n")[0]["n"] == 1
        # question sans résultat -> erreur claire, pas d'exception
        assert [e["type"] for e in inv.investigate("vide", g)][-1] == "error"
    finally:
        g.close()
    print("OK pipeline")


if __name__ == "__main__":
    test_pipeline()
