"""Application configuration for AppleTV-HomeHub."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_data_dir() -> Path:
    return Path.home() / ".local" / "share" / "appletv-homehub"


def _env_files() -> tuple[str, ...]:
    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")).expanduser()
    sync_env = xdg_cfg / "appletv-homehub" / "sync.env"
    return (str(sync_env), ".env")


def _parse_csv_entries(raw: str) -> list[str]:
    """Split comma- or whitespace-separated env lists cleanly while preserving order."""
    seen: set[str] = set()
    items: list[str] = []
    for token in raw.replace("\n", ",").replace(" ", ",").split(","):
        cleaned = token.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            items.append(cleaned)
    return items


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables, .env, or ~/.config/appletv-homehub/sync.env."""

    model_config = SettingsConfigDict(
        env_prefix="HOMEHUB_",
        env_file=_env_files(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8484)
    data_dir: Path = Field(default_factory=_default_data_dir)
    watch_region: str = Field(default="US")
    mock_mode: bool = Field(default=False)
    mock_start_paired: bool = Field(default=False)

    # API Keys (also editable at runtime via Setup UI -> stored in SQLite app_settings)
    tmdb_api_key: str = Field(default="")
    watchmode_api_key: str = Field(default="")
    dtdd_api_key: str = Field(default="")

    # Upstream endpoints (overridable for local integration/E2E testing)
    tmdb_base_url: str = Field(default="https://api.themoviedb.org/3")
    tmdb_image_base_url: str = Field(default="https://image.tmdb.org/t/p")
    youtube_base_url: str = Field(default="https://www.youtube.com")
    itunes_base_url: str = Field(default="https://itunes.apple.com")
    watchmode_base_url: str = Field(default="https://api.watchmode.com/v1")
    dtdd_base_url: str = Field(default="https://www.doesthedogdie.com")

    # Max-allowed adaptive multi-service catalog sync defaults
    sync_enabled: bool = Field(default=True)
    sync_request_interval_sec: float = Field(default=0.0)
    sync_batch_interval_sec: int = Field(default=1800)
    sync_active_interval_sec: int = Field(default=10)
    sync_pages_per_batch: int = Field(default=10)
    sync_max_discover_pages: int = Field(default=500)
    tmdb_max_rps: float = Field(default=35.0)
    tmdb_concurrency: int = Field(default=12)
    dtdd_max_rps: float = Field(default=6.0)
    dtdd_concurrency: int = Field(default=4)
    dtdd_batch_size: int = Field(default=100)
    watchmode_max_rps: float = Field(default=10.0)
    watchmode_concurrency: int = Field(default=4)
    watchmode_batch_size: int = Field(default=100)
    watchmode_reserve_credits: int = Field(default=40)
    itunes_max_rps: float = Field(default=0.31)  # ~18.6/min (Apple official ceiling ~20/min)
    itunes_batch_size: int = Field(default=40)
    artwork_cache_max_mb: int = Field(default=750)

    # Extra trusted hostnames (comma-separated) for custom reverse proxies on LAN
    extra_trusted_hosts: str = Field(default="")

    # N-node Active/Standby High Availability & cross-machine sync (1 to any number of instances)
    sync_peer: str = Field(default="")
    sync_peers: str = Field(default="")
    peer_url: str = Field(default="")
    cluster_peers: str = Field(default="")
    public_url: str = Field(default="")
    failover_enabled: bool = Field(default=True)
    is_default_host: bool = Field(default=False)
    node_priority: int | None = Field(default=None)
    cluster_initial_role: str = Field(default="auto")  # auto | active | standby
    failover_poll_interval_sec: float = Field(default=5.0)
    failover_miss_threshold: int = Field(default=3)
    failover_non_default_wait_sec: float = Field(default=15.0)
    failover_rank_delay_sec: float = Field(default=4.0)
    failover_cooldown_sec: float = Field(default=60.0)
    failover_probe_timeout_sec: float = Field(default=2.0)
    lan_witness_enabled: bool = Field(default=True)
    lan_witness_host: str = Field(default="")
    mdns_alias: str = Field(default="homehub.local")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "homehub.db"

    @property
    def pyatv_storage_path(self) -> Path:
        return self.data_dir / "pyatv_storage.conf"

    @property
    def artwork_dir(self) -> Path:
        return self.data_dir / "artwork_cache"

    @property
    def role_state_path(self) -> Path:
        return self.data_dir / "role.json"

    @property
    def frontend_dist_dir(self) -> Path:
        return Path(__file__).resolve().parents[2] / "frontend" / "dist"

    @property
    def effective_node_priority(self) -> int:
        if self.node_priority is not None:
            return int(self.node_priority)
        return 10 if self.is_default_host else 100

    @property
    def effective_sync_peers(self) -> list[str]:
        return _parse_csv_entries(f"{self.sync_peers},{self.sync_peer}")

    @property
    def effective_peer_urls(self) -> list[str]:
        urls: list[str] = []
        seen: set[str] = set()

        def _add_url(candidate: str) -> None:
            clean = candidate.strip().rstrip("/")
            if not clean:
                return
            parsed = urlparse(clean)
            if parsed.scheme in {"http", "https"} and parsed.netloc and clean not in seen:
                seen.add(clean)
                urls.append(clean)

        for raw in _parse_csv_entries(f"{self.cluster_peers},{self.peer_url}"):
            _add_url(raw)

        if not self.mock_mode:
            for peer in self.effective_sync_peers:
                host = peer.split("@", 1)[-1].strip()
                if host:
                    _add_url(f"http://{host}:{self.port}")
        return urls

    @property
    def effective_peer_url(self) -> str:
        peers = self.effective_peer_urls
        return peers[0] if peers else ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance and ensure local directories exist."""
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.artwork_dir.mkdir(parents=True, exist_ok=True)
    return settings
