"""Seed a graph with the two demo investigations (the second reuses the first's knowledge).

    python scripts/seed_demo.py --offline                # replay demo_snapshot/ (no network, no keys)
    python scripts/seed_demo.py                          # live OpenAlex + GitHub (local cache reused)
    python scripts/seed_demo.py --db data/demo.rl        # any other store

Seeding only adds knowledge (idempotent MERGE writes); it never deletes or replaces an existing
graph. Relate stores have a single owner: stop the Streamlit app before seeding its store.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(ROOT / "src"))

from bridgefinder.config import load_settings  # noqa: E402
from bridgefinder.graph.connection import GraphStore  # noqa: E402
from bridgefinder.orchestrator import Orchestrator  # noqa: E402

DEMO_QUESTIONS = [
    "Investigate how knowledge graphs can improve persistent memory in AI agents. Find relevant academic research "
    "and open-source implementations, then explain the connections.",
    "How are temporal knowledge graphs used for long-term memory in LLM agents?",
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=None, help="store path (default: BRIDGEFINDER_DB_PATH or data/bridgefinder.rl)")
    ap.add_argument("--offline", action="store_true", help="replay the recorded demo snapshot")
    args = ap.parse_args()

    overrides = {"offline": True} if args.offline else {}
    if args.db:
        overrides["db_path"] = Path(args.db).resolve()
    settings = load_settings(**overrides)
    existed = settings.db_path.exists()
    try:
        store = GraphStore(settings.db_path)
    except Exception as exc:
        print(f"Could not open {settings.db_path}: {exc}\nRelate stores have one owner: stop the app using this store and retry.")
        return 2
    try:
        before = store.counts()
        orch = Orchestrator.from_settings(settings, store)
        print(f"{'Adding to existing' if existed else 'Creating'} graph at {settings.db_path} "
              f"({'offline replay of demo_snapshot' if settings.offline else 'live APIs'}; synthesis: {orch.provider_status.label})")
        for i, q in enumerate(DEMO_QUESTIONS, 1):
            res = orch.run(q, progress=lambda ev: print(f"    {ev.elapsed:6.2f}s {ev.stage:<10} {ev.message[:110]}"))
            s = res.analysis.summary()
            print(f"[{i}] {res.id}: {len(res.bundle.papers)} papers, {len(res.bundle.repos)} repos | "
                  f"reused {res.ingestion.papers_reused} papers / {res.ingestion.repos_reused} repos | "
                  f"{s['explicit_links']} explicit links, {s['citation_lineage_paths']} lineage paths, "
                  f"{s['multi_hop_paths']} multi-hop paths, {s['discoveries']} discoveries "
                  f"({s['discoveries_reconfirmed']} re-confirmed) | {res.timings['total']}s")
            if res.bundle.warnings:
                print(f"    warnings: {res.bundle.warnings[:3]}")
        after = store.counts()
    finally:
        store.close()
    added = {k: after["nodes"].get(k, 0) - before["nodes"].get(k, 0) for k in after["nodes"]}
    print("Nodes added: " + ", ".join(f"{k} +{v}" for k, v in added.items() if v))
    print("Done. Start the app with:  streamlit run app.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
