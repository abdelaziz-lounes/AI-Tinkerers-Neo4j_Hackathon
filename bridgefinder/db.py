"""Graphe Relate (embarqué, un fichier, aucun serveur)."""
import os
import relate

DB_PATH = os.getenv("RELATE_DB_PATH", "data/bridgefinder.relate")  # ":memory:" pour un test jetable

CONSTRAINTS = [
    "CREATE CONSTRAINT work_id IF NOT EXISTS FOR (n:Work) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT author_id IF NOT EXISTS FOR (n:Author) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT inst_id IF NOT EXISTS FOR (n:Institution) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT topic_name IF NOT EXISTS FOR (n:Topic) REQUIRE n.name IS UNIQUE",
]


class Graph:
    def __init__(self, path: str = DB_PATH):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.conn = relate.connect(path)
        for c in CONSTRAINTS:
            self.run(c)

    def run(self, query: str, **params) -> list[dict]:
        cur = self.conn.execute(query, params) if params else self.conn.execute(query)
        return [dict(r) for r in cur]

    def close(self):
        self.conn.close()
