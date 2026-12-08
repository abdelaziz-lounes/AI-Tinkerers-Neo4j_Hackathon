"""Bounded, cached, retrying HTTP access shared by the OpenAlex and GitHub connectors.

* Every successful response is cached on disk (JSON) keyed by URL + request params. Credentials
  and the caller's contact email are left out of both the key and the stored entry.
* Transient failures (timeouts, 429, 5xx) are retried with exponential backoff.
* ``offline=True`` never touches the network: it replays the recorded snapshot and
  raises :class:`OfflineCacheMiss` when a request was not recorded.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

USER_AGENT = "BridgeFinder/0.1 (graph investigation prototype; +https://github.com/relatedb/relate)"
SECRET_PARAMS = {"api_key", "access_token", "token"}
# Who is asking, not what is asked: the response is the same without them, and the contact
# email is personal data that must never land in a cache or a committed snapshot.
IDENTITY_PARAMS = {"mailto"}
UNCACHED_PARAMS = SECRET_PARAMS | IDENTITY_PARAMS
RETRY_STATUS = {429, 500, 502, 503, 504}


class ConnectorError(RuntimeError):
    """A data source request failed after bounded retries."""


class RateLimitedError(ConnectorError):
    """The data source reports that its rate limit is exhausted."""


class OfflineCacheMiss(ConnectorError):
    """Offline replay was requested but this call was never recorded."""


@dataclass
class FetchResult:
    data: Any
    from_cache: bool
    url: str
    fetched_at: str


def _cache_key(url: str, params: dict | None, accept: str | None) -> str:
    safe = {k: v for k, v in sorted((params or {}).items()) if k not in UNCACHED_PARAMS}
    raw = json.dumps({"u": url, "p": safe, "a": accept or ""}, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


class CachedHttpClient:
    def __init__(
        self,
        source: str,
        cache_dir: Path,
        *,
        timeout: float = 25.0,
        ttl_hours: int | None = 168,
        offline: bool = False,
        default_headers: dict[str, str] | None = None,
        max_attempts: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
    ) -> None:
        self.source = source
        self.cache_dir = Path(cache_dir) / source
        self.ttl_hours = ttl_hours
        self.offline = offline
        self.max_attempts = max_attempts
        self._sleep = sleep
        headers = {"User-Agent": USER_AGENT}
        headers.update(default_headers or {})
        self._client = httpx.Client(timeout=timeout, headers=headers, transport=transport, follow_redirects=True)
        self.stats = {"network": 0, "cache_hits": 0, "retries": 0}
        self.touched: set[str] = set()  # cache keys read or written (used to record snapshots)

    # ------------------------------------------------------------------ cache
    def _cache_path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _read_cache(self, key: str) -> dict | None:
        path = self._cache_path(key)
        if not path.exists():
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if self.offline or self.ttl_hours is None:
            return entry
        try:
            fetched = datetime.fromisoformat(entry["fetched_at"])
        except (KeyError, ValueError):
            return None
        age_h = (datetime.now(timezone.utc) - fetched).total_seconds() / 3600
        return entry if age_h <= self.ttl_hours else None

    def _write_cache(self, key: str, url: str, params: dict | None, payload: Any, fetched_at: str) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        safe = {k: v for k, v in (params or {}).items() if k not in UNCACHED_PARAMS}
        entry = {"source": self.source, "url": url, "params": safe, "fetched_at": fetched_at, "data": payload}
        tmp = self._cache_path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._cache_path(key))

    # ---------------------------------------------------------------- request
    def get(
        self,
        url: str,
        params: dict | None = None,
        *,
        accept: str | None = None,
        as_text: bool = False,
        allow_404: bool = False,
    ) -> FetchResult:
        key = _cache_key(url, params, accept)
        self.touched.add(key)
        cached = self._read_cache(key)
        if cached is not None:
            self.stats["cache_hits"] += 1
            return FetchResult(cached["data"], True, cached.get("url", url), cached.get("fetched_at", ""))
        if self.offline:
            raise OfflineCacheMiss(f"{self.source}: request not in recorded snapshot ({url})")

        headers = {"Accept": accept} if accept else None
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                self.stats["network"] += 1
                resp = self._client.get(url, params=params, headers=headers)
            except httpx.TransportError as exc:  # timeouts, connection resets
                last_error = exc
                self._backoff(attempt, None)
                continue

            if resp.status_code == 404 and allow_404:
                fetched_at = datetime.now(timezone.utc).isoformat()
                self._write_cache(key, url, params, None, fetched_at)
                return FetchResult(None, False, str(resp.url), fetched_at)

            if resp.status_code == 403 and resp.headers.get("x-ratelimit-remaining") == "0":
                raise RateLimitedError(
                    f"{self.source} rate limit exhausted (resets at {resp.headers.get('x-ratelimit-reset')}). "
                    "Configure a token to raise the limit."
                )
            if resp.status_code in RETRY_STATUS:
                last_error = ConnectorError(f"{self.source} HTTP {resp.status_code}")
                if attempt == self.max_attempts and resp.status_code == 429:
                    raise RateLimitedError(f"{self.source} returned HTTP 429 after {attempt} attempts")
                self._backoff(attempt, resp.headers.get("retry-after"))
                continue
            if resp.status_code >= 400:
                raise ConnectorError(f"{self.source} HTTP {resp.status_code}: {resp.text[:200]}")

            payload = resp.text if as_text else resp.json()
            fetched_at = datetime.now(timezone.utc).isoformat()
            self._write_cache(key, url, params, payload, fetched_at)
            return FetchResult(payload, False, str(resp.url), fetched_at)

        raise ConnectorError(f"{self.source} request failed after {self.max_attempts} attempts: {last_error}")

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        if attempt >= self.max_attempts:
            return
        self.stats["retries"] += 1
        delay = 2 ** (attempt - 1)
        if retry_after:
            try:
                delay = min(float(retry_after), 10.0)
            except ValueError:
                pass
        self._sleep(delay)

    def close(self) -> None:
        self._client.close()
