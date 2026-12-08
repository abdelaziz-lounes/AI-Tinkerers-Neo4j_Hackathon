"""Record real API responses for offline replay, then verify the replay matches.

    python scripts/record_snapshot.py                       # demo snapshot -> demo_snapshot/
    python scripts/record_snapshot.py --out tests/fixtures/snapshot --max-papers 6 --max-repos 5 \
        --max-readmes 4 --max-reference-lookups 4           # small fixture for the test suite

The investigations run against a throwaway Relate store in a temporary directory: the
application graph (data/bridgefinder.rl) is never opened. Responses already in the local HTTP
cache (data/cache) are reused, so recording the questions you just ran costs no API calls.
After export, the snapshot is replayed offline into a second throwaway store and the counts are
compared with the live run; a mismatch exits with status 1.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(ROOT / "src"))

from bridgefinder.config import load_settings  # noqa: E402
from bridgefinder.extraction.entities import utc_now  # noqa: E402
from bridgefinder.graph.connection import GraphStore, relate_version  # noqa: E402
from bridgefinder.orchestrator import Orchestrator  # noqa: E402
from bridgefinder.snapshot import SOURCES, export_snapshot, snapshot_size  # noqa: E402

DEMO_QUESTIONS = [
    "Investigate how knowledge graphs can improve persistent memory in AI agents. Find relevant academic research "
    "and open-source implementations, then explain the connections.",
    "How are temporal knowledge graphs used for long-term memory in LLM agents?",
]


def _signature(result) -> dict:
    s = result.analysis.summary()
    return {
        "papers": sorted(result.bundle.paper_ids()),
        "repos": sorted(result.bundle.repo_ids()),
        "explicit_links": s["explicit_links"],
        "topic_bridges": s["topic_bridges"],
        "citation_lineage_paths": s["citation_lineage_paths"],
        "multi_hop_paths": s["multi_hop_paths"],
        "citations": result.ingestion.citation_links,
        "findings": len(result.answer.findings),
    }


def _run(questions: list[str], settings, pause: float) -> tuple[list[dict], Orchestrator, list[str]]:
    store = GraphStore(settings.db_path)
    try:
        orch = Orchestrator.from_settings(settings, store)
        sigs, warnings = [], []
        for i, q in enumerate(questions):
            if i and pause:
                time.sleep(pause)
            res = orch.run(q)
            sigs.append(_signature(res))
            warnings += res.bundle.warnings
            print(f"  [{i + 1}/{len(questions)}] {len(res.bundle.papers)} papers, {len(res.bundle.repos)} repos, "
                  f"{sigs[-1]['explicit_links']} explicit links, {sigs[-1]['citations']} citations, "
                  f"{res.timings['total']}s, warnings: {len(res.bundle.warnings)}")
        return sigs, orch, warnings
    finally:
        store.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "demo_snapshot"))
    ap.add_argument("--question", action="append", help="question to record (repeatable; default: the two demo questions)")
    ap.add_argument("--seed-cache", default=str(ROOT / "data" / "cache"), help="HTTP cache to reuse ('none' to fetch everything)")
    ap.add_argument("--max-papers", type=int, default=12)
    ap.add_argument("--max-repos", type=int, default=12)
    ap.add_argument("--max-readmes", type=int, default=10)
    ap.add_argument("--max-reference-lookups", type=int, default=10)
    ap.add_argument("--pause", type=float, default=0.0, help="seconds between questions (GitHub search allows 10/min unauthenticated)")
    ap.add_argument("--no-trim", action="store_true", help="keep full API payloads")
    ap.add_argument("--force", action="store_true", help="replace an existing snapshot directory")
    ap.add_argument("--verify", action="store_true", help="only replay an existing snapshot and compare with its MANIFEST")
    args = ap.parse_args()
    if args.verify:
        return verify(Path(args.out).resolve())

    out = Path(args.out).resolve()
    if out.exists() and any(out.iterdir()) and not args.force:
        print(f"{out} already exists and is not empty; pass --force to replace it.")
        return 2
    questions = args.question or DEMO_QUESTIONS
    limits = dict(max_papers=args.max_papers, max_repos=args.max_repos, max_readmes=args.max_readmes,
                  max_reference_lookups=args.max_reference_lookups)

    with tempfile.TemporaryDirectory(prefix="bridgefinder-record-") as tmp:
        tmp = Path(tmp)
        staging = tmp / "cache"
        staging.mkdir()
        if args.seed_cache.lower() != "none":
            for source in SOURCES:
                src = Path(args.seed_cache) / source
                if src.exists():
                    shutil.copytree(src, staging / source)
        if out.exists():  # re-recording: reuse the previous snapshot's responses, then replace it
            for source in SOURCES:
                (staging / source).mkdir(exist_ok=True)
                for f in (out / source).glob("*.json"):
                    if not (staging / source / f.name).exists():
                        shutil.copyfile(f, staging / source / f.name)
            shutil.rmtree(out)

        print(f"Recording {len(questions)} investigation(s) (live APIs, local cache reused)...")
        live = load_settings(cache_dir=staging, offline=False, db_path=tmp / "record.rl", llm_provider="none", **limits)
        live_sigs, orch, warnings = _run(questions, live, args.pause)
        touched = {"openalex": orch.discoverer.openalex.http.touched, "github": orch.discoverer.github.http.touched}
        net = orch.discoverer.openalex.http.stats["network"] + orch.discoverer.github.http.stats["network"]
        counts = export_snapshot(staging, out, touched, trim=not args.no_trim)
        print(f"Exported {counts} responses ({snapshot_size(out) / 1e6:.2f} MB) to {out}; network requests made: {net}")

    manifest = {
        "recorded_at": utc_now(),
        "questions": questions,
        "limits": limits,
        "responses": counts,
        "trimmed": not args.no_trim,
        "relate_db": relate_version(),
        "warnings_during_recording": warnings,
        "replay_matches_live": None,
        "results": live_sigs,
        "note": "Real OpenAlex and GitHub REST responses recorded by BridgeFinder, trimmed to the fields BridgeFinder reads. "
                "Replay with BRIDGEFINDER_OFFLINE=1 (and BRIDGEFINDER_SNAPSHOT_DIR pointing here).",
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    if warnings:
        print(f"Note: {len(warnings)} source warning(s) during recording (see MANIFEST.json).")

    # Verify in a *fresh process* with a different hash seed: request order must not depend on
    # per-process state (set iteration order), or replay would only work inside this process.
    print("Verifying offline replay in a separate process...")
    env = {**os.environ, "PYTHONHASHSEED": str(random.randint(1, 2**31))}
    return subprocess.run([sys.executable, __file__, "--verify", "--out", str(out)], env=env).returncode


def verify(out: Path) -> int:
    manifest_path = out / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory(prefix="bridgefinder-replay-") as tmp:
        # No credentials or contact email: the replay must work on a machine without this .env.
        replay = load_settings(snapshot_dir=out, offline=True, db_path=Path(tmp) / "replay.rl", llm_provider="none",
                               openalex_api_key=None, openalex_email=None, github_token=None, **manifest["limits"])
        replay_sigs, _, _ = _run(manifest["questions"], replay, 0)
    mismatches = [i for i, (a, b) in enumerate(zip(manifest["results"], replay_sigs)) if a != b]
    for i in mismatches:
        print(f"Replay mismatch for question {i + 1}:")
        print(f"  recorded: {manifest['results'][i]}")
        print(f"  replay:   {replay_sigs[i]}")
    manifest["replay_matches_live"] = not mismatches
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    if mismatches:
        return 1
    print("Replay matches the recorded run for every question.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
