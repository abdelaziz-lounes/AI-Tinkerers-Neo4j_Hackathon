"""Test sans LLM : écriture d'une extraction écrite à la main, requêtes, mémoire. Lancer : python tests_smoke.py"""
from src.db import get_graph
from src.ingest import write
from src.schema import *
from src import queries, memory

g = get_graph(":memory:")
ex = Extraction(
    actors=[Actor(name="Jeanne Martin"), Actor(name="Paul Durand")],
    organizations=[Organization(name="Institut Alpha"), Organization(name="Gamma Corp"), Organization(name="Fondation Beta")],
    claims=[Claim(id="c1", statement="La régulation protège", topic="regulation IA", sentiment="pro"),
            Claim(id="c2", statement="La régulation freine", topic="regulation IA", sentiment="contra")],
    affiliations=[Affiliation(actor="Jeanne Martin", organization="Institut Alpha"),
                  Affiliation(actor="Paul Durand", organization="Gamma Corp")],
    funding=[Funding(funder="Fondation Beta", funded="Institut Alpha"), Funding(funder="Fondation Beta", funded="Gamma Corp")],
    supports=[Support(actor="Jeanne Martin", claim_id="c1"), Support(actor="Paul Durand", claim_id="c2")],
    contradictions=[Contradiction(claim_id_a="c1", claim_id_b="c2")])
src = dict(title="S1", url="u", date="2026-01-01", rel="tribune")
write(g, ex, src); write(g, ex, src)  # 2x : idempotent

assert len(g.run("MATCH (n:Actor) RETURN n")) == 2
conflicts = queries.run(g, queries.CONFLICT_OF_INTEREST)
assert {c["funder"] for c in conflicts} == {"Fondation Beta"}, conflicts
assert len(queries.run(g, queries.CLASH_BY_TOPIC, topic="regulation")) == 2
assert queries.run(g, queries.PATH_BETWEEN, a="Jeanne Martin", b="Gamma Corp")
iid = memory.start_investigation(g, "Qui finance les deux camps ?")
t1 = memory.log_task(g, iid, "Extracteur", "lire corpus")
t2 = memory.log_task(g, iid, "Enqueteur", "chercher financeurs", depends_on=t1)
memory.save_finding(g, iid, "Fondation Beta finance les deux camps", ["Fondation Beta"])
assert memory.recall(g, "financeurs") == [] and memory.recall(g, "deux camps")
assert g.run("MATCH (:AgentTask)-[:DEPENDS_ON]->(:AgentTask) RETURN 1 AS x")
print("OK : ingestion idempotente, conflit d'intérêts, clash, chemin, mémoire")
