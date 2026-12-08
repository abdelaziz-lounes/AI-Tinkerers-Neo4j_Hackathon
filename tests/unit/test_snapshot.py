"""Recorded snapshots are safe to commit and replay on any machine."""

import json
from pathlib import Path

import pytest

from bridgefinder.connectors.http import UNCACHED_PARAMS
from bridgefinder.snapshot import export_snapshot

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOTS = [ROOT / "demo_snapshot", ROOT / "tests" / "fixtures" / "snapshot"]


@pytest.mark.parametrize("snapshot", SNAPSHOTS, ids=lambda p: p.parent.name + "/" + p.name)
def test_recorded_requests_hold_no_credentials_or_contact_email(snapshot):
    entries = list(snapshot.glob("*/*.json"))
    assert entries
    for f in entries:
        params = json.loads(f.read_text(encoding="utf-8")).get("params") or {}
        assert not set(params) & UNCACHED_PARAMS, f"{f.parent.name}/{f.name}"


def test_export_scrubs_identity_params_left_by_older_caches(tmp_path):
    cache = tmp_path / "cache" / "openalex"
    cache.mkdir(parents=True)
    entry = {"source": "openalex", "url": "https://api.openalex.org/works",
             "params": {"search": "kg", "mailto": "someone@example.org"},
             "fetched_at": "2026-01-01T00:00:00+00:00", "data": {"results": []}}
    (cache / "k1.json").write_text(json.dumps(entry), encoding="utf-8")
    out = tmp_path / "out"
    counts = export_snapshot(tmp_path / "cache", out, {"openalex": {"k1"}}, trim=False)
    stored = json.loads((out / "openalex" / "k1.json").read_text(encoding="utf-8"))
    assert counts["openalex"] == 1
    assert stored["params"] == {"search": "kg"} and stored["data"] == {"results": []}
