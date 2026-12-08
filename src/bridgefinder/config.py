"""Runtime configuration.

Values come from environment variables (optionally a local ``.env``). Secrets are
read into memory only; :func:`describe_environment` reports *whether* a variable
is set and never its value.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

try:  # optional: a local .env file for convenience
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env", override=False)
except Exception:  # pragma: no cover - dotenv is optional
    pass


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))  # type: ignore[arg-type]
    except ValueError:
        return default


def _env_bool(name: str, default: bool = False) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else PROJECT_ROOT / p


@dataclass(frozen=True)
class Settings:
    db_path: Path = field(default_factory=lambda: _resolve("data/bridgefinder.rl"))
    cache_dir: Path = field(default_factory=lambda: _resolve("data/cache"))
    snapshot_dir: Path = field(default_factory=lambda: _resolve("demo_snapshot"))
    cache_ttl_hours: int = 168
    http_timeout: float = 25.0
    offline: bool = False

    openalex_api_key: str | None = None
    openalex_email: str | None = None
    github_token: str | None = None

    llm_provider: str = "auto"
    anthropic_model: str = "claude-opus-5-5"
    openai_model: str | None = None
    llm_planning: bool = True  # live mode: the LLM also proposes research directions and searches

    max_papers: int = 12
    max_repos: int = 12
    max_readmes: int = 10
    max_reference_lookups: int = 10

    @property
    def http_cache_dir(self) -> Path:
        """Offline mode replays the recorded snapshot; live mode uses the local cache."""
        return self.snapshot_dir if self.offline else self.cache_dir


def load_settings(**overrides) -> Settings:
    base = dict(
        db_path=_resolve(_env("BRIDGEFINDER_DB_PATH", "data/bridgefinder.rl")),  # type: ignore[arg-type]
        cache_dir=_resolve(_env("BRIDGEFINDER_CACHE_DIR", "data/cache")),  # type: ignore[arg-type]
        snapshot_dir=_resolve(_env("BRIDGEFINDER_SNAPSHOT_DIR", "demo_snapshot")),  # type: ignore[arg-type]
        offline=_env_bool("BRIDGEFINDER_OFFLINE", False),
        openalex_api_key=_env("OPENALEX_API_KEY"),
        openalex_email=_env("OPENALEX_EMAIL"),
        github_token=_env("GITHUB_TOKEN") or _env("GH_TOKEN"),
        llm_provider=(_env("BRIDGEFINDER_LLM_PROVIDER", "auto") or "auto").lower(),
        anthropic_model=_env("BRIDGEFINDER_ANTHROPIC_MODEL", "claude-opus-5-5"),  # type: ignore[arg-type]
        openai_model=_env("BRIDGEFINDER_OPENAI_MODEL"),
        max_papers=_env_int("BRIDGEFINDER_MAX_PAPERS", 12),
        max_repos=_env_int("BRIDGEFINDER_MAX_REPOS", 12),
        max_readmes=_env_int("BRIDGEFINDER_MAX_READMES", 10),
        max_reference_lookups=_env_int("BRIDGEFINDER_MAX_REFERENCE_LOOKUPS", 10),
        llm_planning=_env_bool("BRIDGEFINDER_LLM_PLANNING", True),
    )
    base.update(overrides)
    return Settings(**base)


def describe_environment() -> dict[str, bool]:
    """Which relevant variables are present. Values are never returned."""
    names = [
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GITHUB_TOKEN",
        "GH_TOKEN",
        "OPENALEX_API_KEY",
        "OPENALEX_EMAIL",
    ]
    return {name: bool(_env(name)) for name in names}
