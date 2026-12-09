"""Analyste du graphe + critique : chemins courts entre le sujet de l'enquête et chaque domaine voisin,
via une référence partagée, un co-auteur ou une institution commune. Les liens directs (citations) sont exclus."""
from .db import Graph

BRIDGE_QUERY = """
MATCH (i:Investigation {id:$id})-[:SEED]->(w1:Work), (i)-[e:EXPLORED]->(w2:Work)
WHERE w1.id <> w2.id AND NOT (w1)-[:CITES]-(w2)
MATCH p = shortestPath((w1)-[:CITES|AUTHORED|AFFILIATED_WITH*..4]-(w2))
RETURN e.domain AS domain, length(p) AS hops,
       [n IN nodes(p) | {id: n.id, name: coalesce(n.title, n.name, n.id), kind: labels(n)[0]}] AS chain,
       [r IN relationships(p) | type(r)] AS rels
ORDER BY hops
"""

KIND_LABEL = {"Work": "article", "Author": "auteur", "Institution": "institution"}
MAX_PER_HUB = 2        # diversité : pas 10 ponts via le même nœud intermédiaire
MAX_PER_DOMAIN = 4
MAX_PER_SEED = 2       # diversité des points de départ
MAX_TOTAL = 12


def xp_for(hops: int, verified: bool) -> int:
    return 4 + 3 * max(0, hops - 2) + (4 if verified else 0)


def find_bridges(graph: Graph, inv_id: str, resolve_titles=None) -> list[dict]:
    rows = graph.run(BRIDGE_QUERY, id=inv_id)
    bridges, seen, hub, per_dom, per_seed, per_end = [], set(), {}, {}, {}, set()
    for r in rows:
        key = tuple(n["id"] for n in r["chain"])
        mids = [n["id"] for n in r["chain"][1:-1]]
        if (key in seen or per_dom.get(r["domain"], 0) >= MAX_PER_DOMAIN or key[0] in per_seed and per_seed[key[0]] >= MAX_PER_SEED
                or key[-1] in per_end or any(hub.get(m, 0) >= MAX_PER_HUB for m in mids)):
            continue
        seen.add(key)
        per_seed[key[0]] = per_seed.get(key[0], 0) + 1
        per_end.add(key[-1])
        per_dom[r["domain"]] = per_dom.get(r["domain"], 0) + 1
        for m in mids:
            hub[m] = hub.get(m, 0) + 1
        bridges.append({"domain": r["domain"], "hops": r["hops"], "chain": r["chain"], "rels": r["rels"]})
        if len(bridges) == MAX_TOTAL:
            break
    if resolve_titles:  # nomme les références partagées (nœuds connus par leur seul identifiant)
        bare = {n["id"] for b in bridges for n in b["chain"] if n["kind"] == "Work" and n["name"] == n["id"]}
        info = resolve_titles(sorted(bare)) if bare else {}
        for b in bridges:
            for n in b["chain"]:
                if n["id"] in info:
                    n["name"] = info[n["id"]]["title"]
                    n["url"] = info[n["id"]]["url"]
    for b in bridges:
        b["verified"] = verify(b["chain"])
        b["xp"] = xp_for(b["hops"], b["verified"])
    return bridges


def verify(chain: list[dict]) -> bool:
    """Critique à règles : chemin complet, tous les maillons nommés, extrémités = vrais articles.
    Ce n'est pas une validation scientifique du lien."""
    named = all(n["name"] and n["name"] != n["id"] for n in chain)
    return len(chain) >= 3 and named and chain[0]["kind"] == "Work" and chain[-1]["kind"] == "Work"


def describe(bridge: dict) -> str:
    return "  ->  ".join(f"[{KIND_LABEL.get(n['kind'], n['kind'])}] {n['name']}" for n in bridge["chain"])
