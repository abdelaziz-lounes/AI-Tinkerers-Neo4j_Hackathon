"""Serveur BridgeFinder (bibliothèque standard uniquement) : python server.py  ->  http://localhost:8000

POST /api/investigate  {question, provider?, api_key?}  -> flux d'événements (Server-Sent Events) de l'enquête
GET  /api/history      -> enquêtes passées (mémoire persistante dans le graphe Relate)
GET  /api/investigation/<id> -> enquête complète relue depuis le graphe (domaines, ponts, réponse), sans rien relancer
GET  /api/graph/<id>   -> sous-graphe d'une enquête (ses ponts) pour l'affichage
GET  /                 -> interface (web/)
"""
import json
import mimetypes
import os
import pathlib
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from bridgefinder.db import Graph
from bridgefinder.investigate import history, investigate, load_investigation

WEB = pathlib.Path(__file__).parent / "web"
PACE = float(os.getenv("BF_PACE", "0.45"))  # petite pause d'animation entre les agents (0 pour la couper)
GRAPH: Graph | None = None
RUN_LOCK = __import__("threading").Lock()  # une enquête à la fois (le graphe Relate est mono-accès)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"  # connexion fermée en fin de flux : pas de Content-Length requis

    def log_message(self, fmt, *args):  # silencieux : jamais de corps de requête (clé API) dans les logs
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            self._get()
        except Exception as e:  # jamais de connexion coupée sans réponse
            self._json({"error": f"{type(e).__name__}"}, 500)

    def _get(self):
        path = self.path.split("?")[0]
        if path == "/api/history":
            return self._json(history(GRAPH))
        if path.startswith("/api/investigation/"):
            data = load_investigation(GRAPH, path.rsplit("/", 1)[-1])
            return self._json(data) if data else self._json({"error": "not found"}, 404)
        if path.startswith("/api/graph/"):
            return self._json(subgraph(GRAPH, path.rsplit("/", 1)[-1]))
        if path == "/api/health":
            return self._json({"ok": True})
        f = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if WEB.resolve() not in f.parents or not f.is_file():
            return self._json({"error": "not found"}, 404)
        data = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", (mimetypes.guess_type(f.name)[0] or "application/octet-stream") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if self.path != "/api/investigate":
            return self._json({"error": "not found"}, 404)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            question = str(body.get("question", "")).strip()
        except (ValueError, TypeError):
            return self._json({"error": "bad request"}, 400)
        if len(question) < 8 or len(question) > 300:
            return self._json({"error": "La question doit faire entre 8 et 300 caractères."}, 400)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with RUN_LOCK:
            try:
                for ev in investigate(question, GRAPH, provider=body.get("provider") or None,
                                      api_key=body.get("api_key") or None, pace=PACE):
                    self.wfile.write(b"data: " + json.dumps(ev, ensure_ascii=False).encode() + b"\n\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # le navigateur a fermé l'onglet


def subgraph(graph: Graph, inv_id: str) -> dict:
    """Nœuds/arêtes des chemins (ponts) d'une enquête passée, reconstruits depuis les Insight."""
    rows = graph.run("""MATCH (i:Investigation {id:$id})-[:HAS_INSIGHT]->(s:Insight)-[:SUPPORTED_BY]->(w:Work)
                        RETURN s.text AS text, s.domain AS domain, s.hops AS hops, s.verified AS verified,
                               collect({id: w.id, name: coalesce(w.title, w.id), url: w.url}) AS works""", id=inv_id)
    return {"insights": rows}


def main():
    global GRAPH
    port = int(os.getenv("PORT", sys.argv[1] if len(sys.argv) > 1 else 8000))
    GRAPH = Graph()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"BridgeFinder sur http://localhost:{port}  (graphe : {os.getenv('RELATE_DB_PATH', 'data/bridgefinder.relate')})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        GRAPH.close()


if __name__ == "__main__":
    main()
