"""Requêtes Cypher d'investigation (F2/F3)."""

# Conflits d'intérêts : un acteur soutient une claim, son organisation est financée par une org
# qui est elle-même liée à l'acteur de la claim opposée.
CONFLICT_OF_INTEREST = """
MATCH (a:Actor)-[:SUPPORTS]->(c1:Claim)-[:CONTRADICTS]-(c2:Claim)<-[:SUPPORTS]-(b:Actor),
      (a)-[:AFFILIATED_WITH]->(oa:Organization)<-[:FUNDS]-(f:Organization)
RETURN a.name AS actor, c1.statement AS claim, b.name AS opponent,
       c2.statement AS counter_claim, f.name AS funder, oa.name AS org
LIMIT 25
"""

# Point of View Clash : arguments pour / contre un sujet + acteurs.
CLASH_BY_TOPIC = """
MATCH (a:Actor)-[:SUPPORTS]->(c:Claim)
WHERE toLower(c.topic) CONTAINS toLower($topic)
OPTIONAL MATCH (a)-[:AFFILIATED_WITH]->(o:Organization)
OPTIONAL MATCH (c)-[:EXTRACTED_FROM]->(s:Source)
RETURN c.sentiment AS side, c.statement AS claim, a.name AS actor, o.name AS org, s.title AS source
ORDER BY side
"""

# Chemin multi-hop (jusqu'à 4) entre deux entités.
PATH_BETWEEN = """
MATCH p = shortestPath((x {name:$a})-[*..4]-(y {name:$b}))
RETURN p
"""

def run(driver, query, **params):
    with driver.session() as s:
        return [r.data() for r in s.run(query, **params)]
