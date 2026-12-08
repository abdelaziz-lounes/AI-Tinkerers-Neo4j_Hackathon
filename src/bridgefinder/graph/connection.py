"""The single managed connection to the embedded Neo4j Relate store.

Relate facts this module is built around (verified against relate-db 1.6.0):

* Relate is embedded and process-local; a writable store has exactly one owner. A second
  ``relate.connect()`` on the same file - even read-only - fails with ``storage locked``.
* Connections are **thread-affine** (DB-API ``threadsafety = 1``): a connection must be
  used from the thread that opened it. Streamlit reruns run on different threads, so a
  plain cached connection breaks.

``GraphStore`` therefore owns the connection inside one dedicated worker thread and runs
every statement there. Results are converted to plain Python values before they leave
that thread. ``get_store()`` keeps one ``GraphStore`` per database path per process, so
Streamlit reruns reuse it instead of opening competing writable connections.
"""

from __future__ import annotations

import atexit
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, TypeVar

T = TypeVar("T")


def to_plain(value: Any) -> Any:
    """Convert Relate result values (Node, Relationship, Path, temporal…) to plain data."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {k: to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_plain(v) for v in value]
    cls = type(value).__name__
    if cls == "Node":
        return {"_element_id": value.element_id, "_labels": list(value.labels), **to_plain(dict(value.properties))}
    if cls == "Relationship":
        return {"_element_id": value.element_id, "_type": value.type,
                "_start": value.start_node_element_id, "_end": value.end_node_element_id,
                **to_plain(dict(value.properties))}
    if cls == "Path":
        return {"nodes": [to_plain(n) for n in value.nodes], "relationships": [to_plain(r) for r in value.relationships]}
    return str(value)


class GraphStore:
    """Owns one Relate connection on a dedicated thread; safe to call from any thread."""

    def __init__(self, path: str | Path, *, read_only: bool = False) -> None:
        self.path = str(path)
        self.read_only = read_only
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="relate-owner")
        self._conn = None
        self._closed = False
        self._submit(self._open)

    # ------------------------------------------------------------ owner thread
    def _open(self) -> None:
        import relate  # imported here so the native library loads on the owner thread

        self._conn = relate.connect(self.path, read_only=self.read_only)

    def _submit(self, fn: Callable[[], T]) -> T:
        if self._closed:
            raise RuntimeError("GraphStore is closed")
        return self._executor.submit(fn).result()

    def _run(self, cypher: str, params: dict | None) -> list[dict]:
        cursor = self._conn.execute(cypher, params or {})  # type: ignore[union-attr]
        return [{k: to_plain(v) for k, v in dict(row).items()} for row in cursor]

    # ----------------------------------------------------------------- public
    def query(self, cypher: str, params: dict | None = None) -> list[dict]:
        """Run one statement (autocommit) and return rows as plain dicts."""
        return self._submit(lambda: self._run(cypher, params))

    def write_transaction(self, statements: Iterable[tuple[str, dict | None]]) -> int:
        """Run several statements atomically; rolls back everything on any failure."""
        stmts = list(statements)

        def work() -> int:
            conn = self._conn
            conn.autocommit = False  # type: ignore[union-attr]
            try:
                for cypher, params in stmts:
                    conn.execute(cypher, params or {}).fetchall()  # type: ignore[union-attr]
                conn.commit()  # type: ignore[union-attr]
            except Exception:
                conn.rollback()  # type: ignore[union-attr]
                raise
            finally:
                conn.autocommit = True  # type: ignore[union-attr]
            return len(stmts)

        return self._submit(work)

    def flush(self) -> None:
        if self.path != ":memory:":
            self._submit(lambda: self._conn.flush())  # type: ignore[union-attr]

    def counts(self) -> dict[str, dict[str, int]]:
        nodes = self.query("MATCH (n) UNWIND labels(n) AS label RETURN label, count(*) AS c ORDER BY c DESC")
        rels = self.query("MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS c ORDER BY c DESC")
        return {"nodes": {r["label"]: r["c"] for r in nodes}, "relationships": {r["t"]: r["c"] for r in rels}}

    def close(self) -> None:
        if self._closed:
            return
        try:
            self._submit(lambda: self._conn.close())  # type: ignore[union-attr]
        finally:
            self._closed = True
            self._executor.shutdown(wait=True)

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self) -> "GraphStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


_REGISTRY: dict[str, GraphStore] = {}
_REGISTRY_LOCK = threading.Lock()


def get_store(path: str | Path) -> GraphStore:
    """Process-wide singleton per store path (prevents competing writable connections)."""
    key = str(Path(path).resolve()) if str(path) != ":memory:" else ":memory:"
    with _REGISTRY_LOCK:
        store = _REGISTRY.get(key)
        if store is None or store.closed:
            store = GraphStore(path)
            _REGISTRY[key] = store
        return store


def close_all() -> None:
    with _REGISTRY_LOCK:
        for store in _REGISTRY.values():
            try:
                store.close()
            except Exception:
                pass
        _REGISTRY.clear()


atexit.register(close_all)


def relate_version() -> str:
    try:
        from importlib.metadata import version

        return version("relate-db")
    except Exception:  # pragma: no cover
        return "unknown"
