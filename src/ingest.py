"""Ingestion idempotente (MERGE) du corpus dans Neo4j.
Usage : python -m src.ingest data/corpus
Chaque fichier .txt : 1re ligne = titre, 2e = url, 3e = date, 4e = reliability_type, puis le texte.
"""
import sys, pathlib
from .db import get_driver, init_schema
from .extract import extract, chunk
from .schema import Extraction

def write(tx, ex: Extraction, src: dict):
    tx.run("MERGE (s:Source {title:$title}) SET s.url=$url, s.date=$date, s.reliability_type=$rel", **src)
    for a in ex.actors:
        tx.run("MERGE (n:Actor {name:$n}) SET n.role=coalesce(nullif($r,''),n.role)", n=a.name, r=a.role)
    for o in ex.organizations:
        tx.run("MERGE (n:Organization {name:$n}) SET n.sector=$s, n.type=$t", n=o.name, s=o.sector, t=o.type)
    for c in ex.claims:
        key = f"{src['title']}::{c.id}"
        tx.run("""MERGE (c:Claim {key:$k}) SET c.statement=$st, c.topic=$tp, c.sentiment=$se
                  WITH c MATCH (s:Source {title:$title}) MERGE (c)-[:EXTRACTED_FROM]->(s)""",
               k=key, st=c.statement, tp=c.topic, se=c.sentiment, title=src["title"])
    for r in ex.affiliations:
        tx.run("""MERGE (a:Actor {name:$a}) MERGE (o:Organization {name:$o})
                  MERGE (a)-[:AFFILIATED_WITH]->(o)""", a=r.actor, o=r.organization)
    for r in ex.funding:
        tx.run("""MERGE (a:Organization {name:$a}) MERGE (b:Organization {name:$b})
                  MERGE (a)-[:FUNDS]->(b)""", a=r.funder, b=r.funded)
    for r in ex.supports:
        tx.run("""MERGE (a:Actor {name:$a}) WITH a MATCH (c:Claim {key:$k})
                  MERGE (a)-[:SUPPORTS]->(c)""", a=r.actor, k=f"{src['title']}::{r.claim_id}")
    for r in ex.contradictions:
        tx.run("""MATCH (a:Claim {key:$a}), (b:Claim {key:$b}) MERGE (a)-[:CONTRADICTS]->(b)""",
               a=f"{src['title']}::{r.claim_id_a}", b=f"{src['title']}::{r.claim_id_b}")

def main(folder: str):
    driver = get_driver(); init_schema(driver)
    for f in sorted(pathlib.Path(folder).glob("*.txt")):
        title, url, date, rel, *body = f.read_text().splitlines()
        src = dict(title=title, url=url, date=date, rel=rel)
        for i, part in enumerate(chunk("\n".join(body))):
            ex = extract(part)
            with driver.session() as s:
                s.execute_write(write, ex, src)
            print(f"{f.name} chunk {i}: {len(ex.claims)} claims, {len(ex.actors)} actors")
    driver.close()

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/corpus")
