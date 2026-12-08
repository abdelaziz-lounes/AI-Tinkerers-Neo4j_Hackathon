"""Recorded API snapshots for offline replay (demo fallback and fixture-backed tests).

A snapshot is a directory in the HTTP-cache format (``<source>/<sha1>.json``) holding exactly
the real OpenAlex / GitHub responses that one or more investigations used. ``BRIDGEFINDER_OFFLINE=1``
replays it through the normal connectors: nothing is synthesized, and a request that was not
recorded fails with :class:`~bridgefinder.connectors.http.OfflineCacheMiss`.

Responses are trimmed to the fields BridgeFinder reads (GitHub search items carry dozens of
unused ``*_url`` fields; OpenAlex works carry unused metadata). Trimming keeps every field the
parsers use, and ``scripts/record_snapshot.py`` verifies it by replaying the snapshot and
comparing the results with the live run.
"""

from __future__ import annotations

import json
from pathlib import Path

from .connectors.http import UNCACHED_PARAMS
from .connectors.openalex import WORK_FIELDS

README_MAX_CHARS = 60_000  # enrich_with_readme reads at most the first 60k characters
REPO_FIELDS = ("id", "full_name", "name", "description", "html_url", "homepage", "language", "stargazers_count",
               "updated_at", "pushed_at", "topics", "owner")
OWNER_FIELDS = ("id", "login", "type", "html_url")
SOURCES = ("openalex", "github")


def trim_work(work: dict) -> dict:
    keep = set(WORK_FIELDS.split(","))
    out = {k: v for k, v in work.items() if k in keep}
    out["referenced_works"] = list(work.get("referenced_works") or [])[:250]
    out["authorships"] = [
        {
            "author_position": a.get("author_position"),
            "author": {k: (a.get("author") or {}).get(k) for k in ("id", "display_name", "orcid")},
            "institutions": [{k: i.get(k) for k in ("id", "display_name", "country_code")}
                             for i in (a.get("institutions") or [])[:3]],
        }
        for a in (work.get("authorships") or [])[:12]
    ]
    out["topics"] = [{k: t.get(k) for k in ("display_name", "score")} for t in (work.get("topics") or [])[:3]]
    out["keywords"] = [{k: t.get(k) for k in ("display_name", "score")} for t in (work.get("keywords") or [])[:6]]
    loc = work.get("primary_location") or {}
    out["primary_location"] = {"landing_page_url": loc.get("landing_page_url"),
                               "source": {"display_name": (loc.get("source") or {}).get("display_name")}} if loc else None
    return out


def trim_repo(repo: dict) -> dict:
    out = {k: repo.get(k) for k in REPO_FIELDS if k in repo}
    if isinstance(repo.get("owner"), dict):
        out["owner"] = {k: repo["owner"].get(k) for k in OWNER_FIELDS}
    return out


def trim_payload(source: str, data):
    if data is None:
        return None
    if source == "openalex" and isinstance(data, dict) and "results" in data:
        return {"meta": {"count": (data.get("meta") or {}).get("count")},
                "results": [trim_work(w) for w in data.get("results") or []]}
    if source == "github":
        if isinstance(data, str):
            return data[:README_MAX_CHARS]
        if isinstance(data, dict) and "items" in data:
            return {"total_count": data.get("total_count"), "items": [trim_repo(i) for i in data.get("items") or []]}
        if isinstance(data, dict) and "full_name" in data:
            return trim_repo(data)
    return data


def scrub_params(params: dict | None) -> dict:
    """Request params without credentials or the caller's contact email."""
    return {k: v for k, v in (params or {}).items() if k not in UNCACHED_PARAMS}


def export_snapshot(cache_dir: Path, out_dir: Path, touched: dict[str, set[str]], *, trim: bool = True) -> dict[str, int]:
    """Copy the cache entries listed in ``touched`` (per source) into ``out_dir``."""
    counts: dict[str, int] = {}
    for source in SOURCES:
        keys = sorted(touched.get(source, set()))
        dest = out_dir / source
        dest.mkdir(parents=True, exist_ok=True)
        n = 0
        for key in keys:
            src = cache_dir / source / f"{key}.json"
            if not src.exists():  # failed or rate-limited requests are never cached
                continue
            entry = json.loads(src.read_text(encoding="utf-8"))
            # Caches written before identity params were excluded may still hold them.
            entry["params"] = scrub_params(entry.get("params"))
            if trim:
                entry["data"] = trim_payload(source, entry.get("data"))
            (dest / f"{key}.json").write_text(json.dumps(entry, ensure_ascii=False, separators=(",", ":")),
                                              encoding="utf-8")
            n += 1
        counts[source] = n
    return counts


def snapshot_size(path: Path) -> int:
    return sum(f.stat().st_size for f in Path(path).rglob("*.json"))
