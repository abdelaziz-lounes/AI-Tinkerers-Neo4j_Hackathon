"""Recherche de ponts : chemins courts entre un article du domaine A et un du domaine B,
passant par une référence partagée, un co-auteur ou une institution commune."""
from .db import Graph

# Aucun article ne doit appartenir aux deux domaines : on cherche des liens INDIRECTS.
BRIDGE_QUERY = """
MATCH (w1:Work {in_a:true}), (w2:Work {in_b:true})
WHERE w1.id <> w2.id AND NOT w2.in_a = true AND NOT (w1)-[:CITES]-(w2)
MATCH p = shortestPath((w1)-[:CITES|AUTHORED|AFFILIATED_WITH*..4]-(w2))
RETURN w1.id AS a_id, w2.id AS b_id, length(p) AS hops,
       [n IN nodes(p) | {id: n.id, name: coalesce(n.title, n.name, n.id), kind: labels(n)[0]}] AS chain
ORDER BY hops
LIMIT $limit
"""

MAX_PER_HUB = 2
KIND_LABEL = {"Work": "article", "Author": "auteur", "Institution": "institution"}


def find_bridges(graph: Graph, limit: int = 10, resolve_titles=None) -> list[dict]:
    """resolve_titles(ids) -> {id: {title, url}} pour nommer les références partagées (optionnel)."""
    rows = graph.run(BRIDGE_QUERY, limit=limit * 20)
    bridges, seen, used = [], set(), {}
    for r in rows:
        key = tuple(n["id"] for n in r["chain"])
        if key in seen:
            continue
        seen.add(key)
        mids = [n["id"] for n in r["chain"][1:-1]]
        if any(used.get(m, 0) >= MAX_PER_HUB for m in mids):  # diversité : pas 10 ponts via le même hub
            continue
        for m in mids:
            used[m] = used.get(m, 0) + 1
        bridges.append({"hops": r["hops"], "chain": r["chain"], "verified": verify(r["chain"])})
        if len(bridges) == limit:
            break
    if resolve_titles:
        bare = {n["id"] for b in bridges for n in b["chain"] if n["kind"] == "Work" and n["name"] == n["id"]}
        info = resolve_titles(sorted(bare)) if bare else {}
        for b in bridges:
            for n in b["chain"]:
                if n["id"] in info:
                    n["name"] = info[n["id"]]["title"]
            b["verified"] = verify(b["chain"])
    return bridges


def verify(chain: list[dict]) -> bool:
    """Critique à règles : chemin sans trou, extrémités = vrais articles titrés (pas une référence nue)."""
    ends = (chain[0], chain[-1])
    named = all(n["name"] and n["name"] != n["id"] for n in chain)
    return len(chain) >= 3 and named and all(n["kind"] == "Work" for n in ends)


def describe(bridge: dict) -> str:
    return "  ->  ".join(f"[{KIND_LABEL.get(n['kind'], n['kind'])}] {n['name']}" for n in bridge["chain"])
