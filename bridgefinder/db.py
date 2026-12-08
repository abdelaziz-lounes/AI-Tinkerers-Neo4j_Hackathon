"""Graphe Relate (embarqué, un fichier, aucun serveur) : connaissances ET mémoire des agents."""
import os
import queue
import threading
import relate

DB_PATH = os.getenv("RELATE_DB_PATH", "data/bridgefinder.relate")  # ":memory:" pour un test jetable

CONSTRAINTS = [
    "CREATE CONSTRAINT work_id IF NOT EXISTS FOR (n:Work) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT author_id IF NOT EXISTS FOR (n:Author) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT inst_id IF NOT EXISTS FOR (n:Institution) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT topic_name IF NOT EXISTS FOR (n:Topic) REQUIRE n.name IS UNIQUE",
    "CREATE CONSTRAINT domain_id IF NOT EXISTS FOR (n:Domain) REQUIRE n.id IS UNIQUE",
    "CREATE CONSTRAINT inv_id IF NOT EXISTS FOR (n:Investigation) REQUIRE n.id IS UNIQUE",
]


class Graph:
    """Une connexion Relate est liée à son thread : un thread dédié la possède, toutes les requêtes passent par lui
    (accès sérialisés, utilisable depuis le serveur multi-thread)."""

    def __init__(self, path: str = DB_PATH):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._q: queue.Queue = queue.Queue()
        ready: queue.Queue = queue.Queue()
        self._t = threading.Thread(target=self._worker, args=(path, ready), daemon=True, name="relate-db")
        self._t.start()
        err = ready.get()
        if err:
            raise err
        for c in CONSTRAINTS:
            self.run(c)

    def _worker(self, path, ready):
        try:
            conn = relate.connect(path)
        except Exception as e:  # remonté à l'appelant
            ready.put(e)
            return
        ready.put(None)
        while True:
            item = self._q.get()
            if item is None:
                break
            query, params, out = item
            try:
                if isinstance(query, list):  # lot : une seule transaction (un seul commit disque)
                    conn.autocommit = False
                    try:
                        for q, p in query:
                            conn.execute(q, p) if p else conn.execute(q)
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise
                    finally:
                        conn.autocommit = True
                    out.put((True, []))
                else:
                    cur = conn.execute(query, params) if params else conn.execute(query)
                    out.put((True, [dict(r) for r in cur]))
            except Exception as e:
                out.put((False, e))
        conn.close()

    def run(self, query: str, **params) -> list[dict]:
        out: queue.Queue = queue.Queue(maxsize=1)
        self._q.put((query, params, out))
        ok, res = out.get()
        if not ok:
            raise res
        return res

    def batch(self, statements: list[tuple[str, dict]]):
        """Exécute plusieurs écritures dans UNE transaction (beaucoup plus rapide sur le fichier persistant)."""
        if statements:
            out: queue.Queue = queue.Queue(maxsize=1)
            self._q.put((statements, None, out))
            ok, res = out.get()
            if not ok:
                raise res

    def close(self):
        self._q.put(None)
        self._t.join(timeout=10)
