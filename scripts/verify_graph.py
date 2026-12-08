"""Integrity report for an BridgeFinder graph store.

    python scripts/verify_graph.py                    # the app graph (BRIDGEFINDER_DB_PATH or data/bridgefinder.rl)
    python scripts/verify_graph.py --db data/demo.rl --json

Read-only. Relate stores have a single owner, so stop the Streamlit app (or any other process
using the store) first. Exits 1 if any check fails.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(ROOT / "src"))

from bridgefinder.config import load_settings  # noqa: E402
from bridgefinder.graph import queries as Q  # noqa: E402
from bridgefinder.graph.connection import GraphStore, relate_version  # noqa: E402
from bridgefinder.graph.integrity import graph_summary, run_checks  # noqa: E402
from bridgefinder.graph.traversal import shortest_paths  # noqa: E402
from bridgefinder.reasoning.paths import explain_path, render_path  # noqa: E402

SAMPLE_PATHS = """
MATCH (i:Investigation {status: 'completed'})-[:DISCOVERED]->(p:Paper)
WITH i, p ORDER BY i.created_at DESC, p.cited_by_count DESC LIMIT 4
MATCH (i)-[:DISCOVERED]->(r:Repository)
RETURN p.openalex_id AS paper, r.github_id AS repo LIMIT 16
"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="store path (default: BRIDGEFINDER_DB_PATH or data/bridgefinder.rl)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    path = Path(args.db) if args.db else load_settings().db_path
    if not path.exists():
        print(f"No graph store at {path}. Run the app or scripts/seed_demo.py first.")
        return 2
    try:
        store = GraphStore(path, read_only=True)
    except Exception as exc:  # most often: the Streamlit app owns the store
        print(f"Could not open {path}: {exc}\nRelate stores have one owner: stop the app using this store and retry.")
        return 2
    try:
        checks = run_checks(store)
        summary = graph_summary(store)
        pairs = [(r["paper"], r["repo"]) for r in store.query(SAMPLE_PATHS)]
        documented = shortest_paths(store, pairs, max_hops=5, factual_only=True)
        have = {(f["paper_id"], f["repo_id"]) for f in documented}
        thematic = shortest_paths(store, [p for p in pairs if p not in have], max_hops=5)
        paths = []
        for f in documented + thematic:
            kind, _ = explain_path(f["nodes"], f["rels"])
            if kind == "thematic" and len(f["rels"]) == 2:
                continue  # paper -topic- repository: a plain topic bridge, not a multi-hop path
            paths.append({"kind": kind, "hops": len(f["rels"]), "path": render_path(f["nodes"], f["rels"])})
        # most informative first: documented chains, then longer paths
        paths = sorted(paths, key=lambda p: (p["kind"] != "documented", -p["hops"]))[:4]
        recent = Q.run(store, Q.LIST_INVESTIGATIONS, limit=5)
    finally:
        store.close()

    failed = [c for c in checks if not c.ok]
    if args.json:
        print(json.dumps({"store": str(path), "relate_db": relate_version(), "summary": summary,
                          "checks": [c.__dict__ for c in checks], "sample_paths": paths, "ok": not failed}, indent=2))
        return 1 if failed else 0

    print(f"Store: {path}  (relate-db {relate_version()})")
    print("Nodes: " + ", ".join(f"{k} {v}" for k, v in summary["nodes"].items()))
    print("Relationships: " + ", ".join(f"{k} {v}" for k, v in summary["relationships"].items()))
    print("Investigations: " + (", ".join(f"{k} {v}" for k, v in summary["investigations"].items()) or "none"))
    for inv in recent:
        print(f"  - [{inv['status']}] {inv['query'][:90]}  ({inv['entities']} entities, {inv['discoveries']} discoveries)")
    print("\nIntegrity checks:")
    for c in checks:
        print(f"  {'PASS' if c.ok else 'FAIL'}  {c.name}: {c.value}   ({c.detail})")
    if paths:
        print("\nSample multi-hop paths (recomputed now):")
        for p in paths:
            print(f"  [{p['kind']}, {p['hops']} hops] {p['path']}")
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
