"""Accès au graphe : Relate (embarqué, un simple fichier, aucun serveur)."""
import os
import relate
from dotenv import load_dotenv

load_dotenv()

DB_PATH = os.getenv("RELATE_DB_PATH", "data/agoragraph.relate")  # ":memory:" pour un test jetable

CONSTRAINTS = [
    "CREATE CONSTRAINT actor_name IF NOT EXISTS FOR (n:Actor) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT org_name IF NOT EXISTS FOR (n:Organization) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT claim_key IF NOT EXISTS FOR (n:Claim) REQUIRE n.key IS UNIQUE",
    "CREATE CONSTRAINT source_title IF NOT EXISTS FOR (n:Source) REQUIRE n.title IS UNIQUE",
]


class Graph:
    """Petit wrapper : run(cypher, **params) -> liste de dicts (vide pour une écriture)."""

    def __init__(self, path: str = DB_PATH):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.conn = relate.connect(path)

    def run(self, query: str, **params) -> list[dict]:
        cur = self.conn.execute(query, params) if params else self.conn.execute(query)
        return [dict(r) for r in cur]

    def init_schema(self):
        for c in CONSTRAINTS:
            self.run(c)

    def close(self):
        self.conn.close()


def get_graph(path: str = DB_PATH) -> Graph:
    g = Graph(path)
    g.init_schema()
    return g
