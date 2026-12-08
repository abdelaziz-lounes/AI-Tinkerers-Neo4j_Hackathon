"""Charge des articles normalisés dans le graphe (MERGE idempotent)."""
from .db import Graph


def load(graph: Graph, a_works: list[dict], b_works: list[dict]):
    ids_a = {w["id"] for w in a_works}
    ids_b = {w["id"] for w in b_works}
    seen = {}
    for w in a_works + b_works:
        seen[w["id"]] = w
    for w in seen.values():
        graph.run("""MERGE (n:Work {id:$id})
                     SET n.title=$title, n.year=$year, n.url=$url, n.in_a=$a, n.in_b=$b""",
                  id=w["id"], title=w["title"], year=w["year"], url=w["url"],
                  a=w["id"] in ids_a, b=w["id"] in ids_b)
        for t in w["topics"]:
            graph.run("""MERGE (t:Topic {name:$t}) WITH t MATCH (n:Work {id:$id})
                         MERGE (n)-[:HAS_TOPIC]->(t)""", t=t, id=w["id"])
        for au in w["authors"]:
            graph.run("""MERGE (a:Author {id:$aid}) SET a.name=$name WITH a MATCH (n:Work {id:$id})
                         MERGE (a)-[:AUTHORED]->(n)""", aid=au["id"], name=au["name"], id=w["id"])
            for i in au["institutions"]:
                graph.run("""MERGE (i:Institution {id:$iid}) SET i.name=$name WITH i MATCH (a:Author {id:$aid})
                             MERGE (a)-[:AFFILIATED_WITH]->(i)""", iid=i["id"], name=i["name"], aid=au["id"])
        for c in w["cites"]:  # cible non chargée = nœud "référence partagée" (id seul)
            graph.run("""MERGE (r:Work {id:$c}) WITH r MATCH (n:Work {id:$id})
                         MERGE (n)-[:CITES]->(r)""", c=c, id=w["id"])
