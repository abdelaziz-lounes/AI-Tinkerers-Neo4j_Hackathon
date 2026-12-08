"""Bounded, cached, retrying HTTP access (pytest-httpx intercepts the transport)."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from bridgefinder.connectors.http import CachedHttpClient, ConnectorError, OfflineCacheMiss, RateLimitedError

URL = "https://api.example.org/works"


def _client(tmp_path, **kw):
    sleeps = []
    client = CachedHttpClient("src", tmp_path, sleep=sleeps.append, **kw)
    return client, sleeps


def test_second_call_is_served_from_cache(tmp_path, httpx_mock):
    httpx_mock.add_response(json={"results": [1, 2]})
    client, _ = _client(tmp_path)
    first = client.get(URL, {"q": "kg"})
    second = client.get(URL, {"q": "kg"})
    assert first.data == second.data == {"results": [1, 2]}
    assert (first.from_cache, second.from_cache) == (False, True)
    assert client.stats == {"network": 1, "cache_hits": 1, "retries": 0}


def test_transient_errors_are_retried_with_backoff(tmp_path, httpx_mock):
    httpx_mock.add_exception(httpx.ReadTimeout("slow"))
    httpx_mock.add_response(status_code=503)
    httpx_mock.add_response(json={"ok": True})
    client, sleeps = _client(tmp_path)
    assert client.get(URL).data == {"ok": True}
    assert client.stats["retries"] == 2 and sleeps == [1, 2]


def test_retry_after_header_is_honoured(tmp_path, httpx_mock):
    httpx_mock.add_response(status_code=429, headers={"retry-after": "3"})
    httpx_mock.add_response(json={"ok": True})
    client, sleeps = _client(tmp_path)
    client.get(URL)
    assert sleeps == [3.0]


def test_persistent_429_raises_rate_limited(tmp_path, httpx_mock):
    for _ in range(3):
        httpx_mock.add_response(status_code=429)
    client, _ = _client(tmp_path)
    with pytest.raises(RateLimitedError):
        client.get(URL)


def test_github_style_exhausted_quota_is_not_retried(tmp_path, httpx_mock):
    httpx_mock.add_response(status_code=403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1"})
    client, sleeps = _client(tmp_path)
    with pytest.raises(RateLimitedError, match="token"):
        client.get(URL)
    assert sleeps == [] and client.stats["network"] == 1


def test_client_errors_fail_immediately(tmp_path, httpx_mock):
    httpx_mock.add_response(status_code=400, text="bad filter")
    client, _ = _client(tmp_path)
    with pytest.raises(ConnectorError, match="400"):
        client.get(URL)


def test_allowed_404_is_cached_as_none(tmp_path, httpx_mock):
    httpx_mock.add_response(status_code=404)
    client, _ = _client(tmp_path)
    assert client.get(URL + "/missing", allow_404=True).data is None
    assert client.get(URL + "/missing", allow_404=True).from_cache


def test_text_responses(tmp_path, httpx_mock):
    httpx_mock.add_response(text="# README\nhello")
    client, _ = _client(tmp_path)
    assert client.get(URL + "/readme", as_text=True).data == "# README\nhello"


def test_secrets_never_reach_the_cache(tmp_path, httpx_mock):
    httpx_mock.add_response(json={"ok": True})
    client, _ = _client(tmp_path)
    client.get(URL, {"q": "kg", "api_key": "SECRET-123"})
    files = list((tmp_path / "src").glob("*.json"))
    assert len(files) == 1 and "SECRET-123" not in files[0].read_text(encoding="utf-8")
    # the key does not change the cache identity either
    assert client.get(URL, {"q": "kg", "api_key": "OTHER"}).from_cache


def test_contact_email_is_neither_stored_nor_part_of_the_key(tmp_path, httpx_mock):
    httpx_mock.add_response(json={"ok": True})
    client, _ = _client(tmp_path)
    client.get(URL, {"q": "kg", "mailto": "someone@example.org"})
    files = list((tmp_path / "src").glob("*.json"))
    assert len(files) == 1 and "someone@example.org" not in files[0].read_text(encoding="utf-8")
    # a recording made with one contact email replays with another one, or with none
    offline, _ = _client(tmp_path, offline=True)
    assert offline.get(URL, {"q": "kg"}).data == {"ok": True}
    assert offline.get(URL, {"q": "kg", "mailto": "other@example.org"}).from_cache


def test_expired_entries_are_refetched(tmp_path, httpx_mock):
    httpx_mock.add_response(json={"v": 1})
    httpx_mock.add_response(json={"v": 2})
    client, _ = _client(tmp_path, ttl_hours=1)
    client.get(URL)
    path = next((tmp_path / "src").glob("*.json"))
    entry = json.loads(path.read_text(encoding="utf-8"))
    entry["fetched_at"] = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    path.write_text(json.dumps(entry), encoding="utf-8")
    assert client.get(URL).data == {"v": 2}


def test_offline_replays_recordings_and_never_touches_network(tmp_path, httpx_mock):
    httpx_mock.add_response(json={"recorded": True})
    online, _ = _client(tmp_path)
    online.get(URL, {"q": "kg"})
    offline, _ = _client(tmp_path, offline=True)
    assert offline.get(URL, {"q": "kg"}).data == {"recorded": True}
    with pytest.raises(OfflineCacheMiss):
        offline.get(URL, {"q": "never recorded"})
    assert offline.stats["network"] == 0
    assert len(offline.touched) == 2
