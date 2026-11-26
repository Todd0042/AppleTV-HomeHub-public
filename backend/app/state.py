"""Application service container wiring repository, Apple TV adapter, catalog, and sync worker."""

from __future__ import annotations

from fastapi import HTTPException, Request

from .atv.adapter import AppleTVAdapter
from .atv.manager import DeviceManager, WebSocketHub
from .atv.mock_adapter import MockAppleTVAdapter
from .atv.pyatv_adapter import RealPyATVAdapter
from .catalog.artwork import ArtworkCache
from .catalog.dtdd import DtddClient
from .catalog.itunes import AppleITunesClient
from .catalog.rate_limiter import AsyncRateLimiter, MonthlyQuotaTracker
from .catalog.sync_worker import CatalogSyncWorker
from .catalog.tmdb import TMDBClient
from .catalog.youtube import YouTubeSearchClient
from .config import Settings
from .db.repository import DatabaseRepository
from .providers.deeplinks import DeepLinkLauncher


class HomeHubContainer:
    """Lifecycle-managed dependency container stored on app.state.hub."""

    def __init__(self, settings: Settings, adapter: AppleTVAdapter | None = None) -> None:
        self.settings = settings
        self.repo = DatabaseRepository(settings.db_path)
        self.ws_hub = WebSocketHub()
        if adapter is not None:
            self.adapter = adapter
        elif settings.mock_mode:
            self.adapter = MockAppleTVAdapter(start_paired=settings.mock_start_paired)
        else:
            self.adapter = RealPyATVAdapter(settings.pyatv_storage_path)

        self.devices = DeviceManager(self.adapter, self.repo, self.ws_hub)
        self.artwork = ArtworkCache(
            settings.artwork_dir,
            settings.tmdb_image_base_url,
            max_mb=settings.artwork_cache_max_mb,
        )
        tmdb_limiter = AsyncRateLimiter(
            "tmdb",
            max_rps=settings.tmdb_max_rps,
            min_rps=4.0,
            concurrency=settings.tmdb_concurrency,
        )
        dtdd_limiter = AsyncRateLimiter(
            "dtdd",
            max_rps=settings.dtdd_max_rps,
            min_rps=0.5,
            concurrency=settings.dtdd_concurrency,
        )
        watchmode_limiter = AsyncRateLimiter(
            "watchmode",
            max_rps=settings.watchmode_max_rps,
            min_rps=1.0,
            concurrency=settings.watchmode_concurrency,
        )
        itunes_limiter = AsyncRateLimiter(
            "itunes",
            max_rps=settings.itunes_max_rps,
            min_rps=0.1,
            concurrency=1,
        )
        watchmode_quota = MonthlyQuotaTracker(reserve_credits=settings.watchmode_reserve_credits)

        self.tmdb = TMDBClient(settings.tmdb_base_url, limiter=tmdb_limiter)
        self.dtdd = DtddClient(settings.dtdd_base_url, limiter=dtdd_limiter)
        self.youtube = YouTubeSearchClient(settings.youtube_base_url)
        self.itunes = AppleITunesClient(settings.itunes_base_url, limiter=itunes_limiter)
        self.deeplinks = DeepLinkLauncher(
            self.repo,
            self.devices,
            self.itunes,
            watchmode_base_url=settings.watchmode_base_url,
            watchmode_limiter=watchmode_limiter,
            watchmode_quota=watchmode_quota,
        )
        self.sync_worker = CatalogSyncWorker(
            settings,
            self.repo,
            self.tmdb,
            self.artwork,
            self.dtdd,
            deeplinks=self.deeplinks,
        )

    async def start(self) -> None:
        await self.repo.init()
        await self.devices.start()
        await self.sync_worker.start()

    async def stop(self) -> None:
        await self.sync_worker.stop()
        await self.devices.stop()
        await self.deeplinks.close()
        await self.itunes.close()
        await self.youtube.close()
        await self.tmdb.close()
        await self.dtdd.close()
        await self.artwork.close()
        await self.repo.close()


def get_hub(request: Request) -> HomeHubContainer:
    """FastAPI dependency returning the initialized HomeHubContainer when this node is active."""
    cluster = getattr(request.app.state, "cluster", None)
    if cluster is not None:
        if cluster.hub is None or cluster.role != "active":
            raise HTTPException(
                status_code=503,
                detail="AppleTV-HomeHub is currently in standby mode.",
            )
        return cluster.hub
    hub = getattr(request.app.state, "hub", None)
    if hub is None:
        raise HTTPException(status_code=503, detail="AppleTV-HomeHub is not ready.")
    return hub


def get_cluster(request: Request):
    """FastAPI dependency returning the ClusterController."""
    return request.app.state.cluster
