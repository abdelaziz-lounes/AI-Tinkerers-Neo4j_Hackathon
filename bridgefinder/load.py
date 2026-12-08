"""Écrit articles, auteurs, institutions, thèmes, domaines et l'investigation dans le graphe (MERGE idempotent)."""
import uuid

from .db import Graph


def load_works(graph: Graph, works: list[dict]):
    stmts: list[tuple[str, dict]] = []
    run = lambda q, **p: stmts.append((q, p))  # noqa: E731 - regroupé en une transaction
    for w in works:
        run("MERGE (n:Work {id:$id}) SET n.title=$title, n.year=$year, n.url=$url",
                  id=w["id"], title=w["title"], year=w["year"], url=w["url"])
        if w.get("domain"):
            run("""MERGE (d:Domain {id:$did}) SET d.name=$dn WITH d MATCH (n:Work {id:$id})
                         MERGE (n)-[:IN_DOMAIN]->(d)""", did=w["domain"]["id"], dn=w["domain"]["name"], id=w["id"])
        for t in w["topics"]:
            run("""MERGE (t:Topic {name:$t}) WITH t MATCH (n:Work {id:$id})
                         MERGE (n)-[:HAS_TOPIC]->(t)""", t=t, id=w["id"])
        for au in w["authors"]:
            run("""MERGE (a:Author {id:$aid}) SET a.name=$name WITH a MATCH (n:Work {id:$id})
                         MERGE (a)-[:AUTHORED]->(n)""", aid=au["id"], name=au["name"], id=w["id"])
            for i in au["institutions"]:
                run("""MERGE (i:Institution {id:$iid}) SET i.name=$name WITH i MATCH (a:Author {id:$aid})
                             MERGE (a)-[:AFFILIATED_WITH]->(i)""", iid=i["id"], name=i["name"], aid=au["id"])
        for c in w["cites"]:  # cible non chargée = nœud « référence partagée » (id seul)
            run("""MERGE (r:Work {id:$c}) WITH r MATCH (n:Work {id:$id})
                         MERGE (n)-[:CITES]->(r)""", c=c, id=w["id"])
    graph.batch(stmts)


def start_investigation(graph: Graph, question: str, seed: list[dict], explored: dict[str, list[dict]]) -> str:
    """Crée l'investigation et la relie à ses articles : SEED (le sujet) et EXPLORED {domain} (domaines voisins)."""
    iid = uuid.uuid4().hex[:12]
    graph.run("CREATE (:Investigation {id:$id, question:$q, created:datetime()})", id=iid, q=question)
    load_works(graph, seed)
    links = [("MATCH (i:Investigation {id:$i}), (w:Work {id:$w}) MERGE (i)-[:SEED]->(w)", {"i": iid, "w": w["id"]}) for w in seed]
    for dom, works in explored.items():
        load_works(graph, works)
        links += [("MATCH (i:Investigation {id:$i}), (w:Work {id:$w}) MERGE (i)-[:EXPLORED {domain:$d}]->(w)",
                   {"i": iid, "w": w["id"], "d": dom}) for w in works]
    graph.batch(links)
    return iid
