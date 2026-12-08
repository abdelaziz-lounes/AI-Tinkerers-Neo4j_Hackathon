"""Command-line investigation: python -m bridgefinder "your question" [--db PATH] [--offline]."""

from __future__ import annotations

import argparse
import sys

from .config import load_settings
from .graph.connection import GraphStore
from .orchestrator import Orchestrator


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bridgefinder", description="Run one BridgeFinder investigation from the command line.")
    parser.add_argument("question")
    parser.add_argument("--db", help="Relate store path (default: BRIDGEFINDER_DB_PATH or data/bridgefinder.rl)")
    parser.add_argument("--offline", action="store_true", help="Replay the recorded demo snapshot (no network)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    overrides = {"offline": True} if args.offline else {}
    if args.db:
        from pathlib import Path
        overrides["db_path"] = Path(args.db)
    settings = load_settings(**overrides)
    store = GraphStore(settings.db_path)
    try:
        orch = Orchestrator.from_settings(settings, store)
        result = orch.run(args.question, progress=lambda ev: print(f"[{ev.elapsed:6.2f}s] {ev.stage:<10} {ev.message}"))
        print("\n=== ANSWER (" + result.answer.method + ") ===")
        print(result.answer.summary + "\n")
        for f in result.answer.findings:
            print(f"- [{f.basis}/{f.confidence}] {f.title}: {f.statement}")
        print("\nEvidence:")
        for item in result.pack.items:
            print(f"  [{item.ref}] {'direct' if item.direct else 'inferred'} | {item.title[:90]} | {item.url or ''}")
        print("\nLimitations:")
        for lim in result.answer.limitations:
            print(f"  - {lim}")
        print("\nGraph:", store.counts())
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
