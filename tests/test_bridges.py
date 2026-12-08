"""Test sans réseau ni clé : données synthétiques (FICTIVES), vérifie le pont via co-auteur et référence partagée."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from bridgefinder.db import Graph
from bridgefinder.load import load
from bridgefinder.bridges import find_bridges


def W(i, title, authors=(), cites=(), topics=()):
    return {"id": i, "title": title, "year": 2024, "url": f"https://example.invalid/{i}", "topics": list(topics),
            "authors": [{"id": a, "name": f"Auteur {a}", "institutions": []} for a in authors], "cites": list(cites)}


def test_bridges():
    g = Graph(":memory:")
    a = [W("W1", "Fictif A1", ["A_x"], ["W9"], ["T1"]), W("W2", "Fictif A2", ["A_y"])]
    b = [W("W3", "Fictif B1", ["A_x"], [], ["T2"]),   # co-auteur A_x : pont de 2 sauts
         W("W4", "Fictif B2", ["A_z"], ["W9"])]       # référence partagée W9 : pont de 2 sauts
    load(g, a, b); load(g, a, b)  # idempotent
    assert g.run("MATCH (n:Work {id:'W1'}) RETURN count(n) AS n")[0]["n"] == 1
    raw = find_bridges(g)  # sans titre pour W9 : le pont par référence partagée n'est PAS vérifié
    assert {tuple(n["id"] for n in x["chain"]): x["verified"] for x in raw}[("W1", "W9", "W4")] is False
    bridges = find_bridges(g, resolve_titles=lambda ids: {i: {"title": "Fictif ref " + i, "url": ""} for i in ids})
    assert bridges and all(x["verified"] for x in bridges), bridges
    pairs = {(x["chain"][0]["id"], x["chain"][-1]["id"]) for x in bridges}
    assert ("W1", "W3") in pairs and ("W1", "W4") in pairs, pairs
    assert not any(x["chain"][-1]["id"] in ("W1", "W2") for x in bridges)
    g.close()
    print("OK", len(bridges), "ponts")


if __name__ == "__main__":
    test_bridges()
