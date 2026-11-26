"""High-throughput adaptive multi-service background catalog builder and enrichment engine."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ..config import Settings
from ..db.repository import DatabaseRepository, utc_now_iso
from ..providers.deeplinks import DeepLinkLauncher, WatchmodeRateLimitError
from ..providers.registry import PROVIDER_BY_ID, tmdb_ids_for_providers
from .artwork import ArtworkCache
from .dtdd import DtddClient, DtddRateLimitError
from .itunes import ITunesRateLimitError
from .rate_limiter import background_sync_context, is_background_task
from .tmdb import RateLimitError, TMDBClient

logger = logging.getLogger(__name__)


@dataclass
class SyncState:
    """Observable status of the multi-service local catalog builder."""

    running: bool = False
    paused: bool = False
    tmdb_configured: bool = False
    watchmode_configured: bool = False
    dtdd_configured: bool = False
    last_sync_at: str = ""
    last_error: str = ""
    rate_limited_until: str = ""
    movie_next_page: int = 1
    tv_next_page: int = 1
    items_synced_total: int = 0
    last_batch_count: int = 0
    region: str = "US"


class CatalogSyncWorker:
    """Runs TMDB, Watchmode, DTDD, and iTunes concurrently up to each service's official limits."""

    def __init__(
        self,
        settings: Settings,
        repo: DatabaseRepository,
        tmdb: TMDBClient,
        artwork: ArtworkCache,
        dtdd: DtddClient | None = None,
        deeplinks: DeepLinkLauncher | None = None,
    ) -> None:
        self.settings = settings
        self.repo = repo
        self.tmdb = tmdb
        self.artwork = artwork
        self.dtdd = dtdd
        self.deeplinks = deeplinks
        self.state = SyncState(region=settings.watch_region)
        self._tasks: list[asyncio.Task[None]] = []
        self._batch_lock = asyncio.Lock()
        self._dtdd_lock = asyncio.Lock()
        self._watchmode_lock = asyncio.Lock()
        self._itunes_lock = asyncio.Lock()
        self._stopping = False

    async def get_tmdb_key(self) -> str:
        stored = await self.repo.get_setting("tmdb_api_key", "")
        return (stored or self.settings.tmdb_api_key).strip()

    async def get_watchmode_key(self) -> str:
        stored = await self.repo.get_setting("watchmode_api_key", "")
        return (stored or self.settings.watchmode_api_key).strip()

    async def get_dtdd_key(self) -> str:
        stored = await self.repo.get_setting("dtdd_api_key", "")
        return (stored or self.settings.dtdd_api_key).strip()

    async def get_watch_region(self) -> str:
        stored = await self.repo.get_setting("watch_region", "")
        return (stored or self.settings.watch_region or "US").upper()

    async def is_paused(self) -> bool:
        val = await self.repo.get_setting("sync_paused", "")
        if val in {"0", "1"}:
            return val == "1"
        return not self.settings.sync_enabled

    async def start(self) -> None:
        self._stopping = False
        await self.refresh_state_flags()
        self._tasks = [
            asyncio.create_task(self._tmdb_loop()),
            asyncio.create_task(self._dtdd_loop()),
            asyncio.create_task(self._watchmode_loop()),
            asyncio.create_task(self._itunes_loop()),
        ]

    async def stop(self) -> None:
        self._stopping = True
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._tasks.clear()

    async def refresh_state_flags(self) -> dict[str, Any]:
        self.state.tmdb_configured = bool(await self.get_tmdb_key())
        self.state.watchmode_configured = bool(await self.get_watchmode_key())
        self.state.dtdd_configured = bool(await self.get_dtdd_key())
        self.state.paused = await self.is_paused()
        self.state.region = await self.get_watch_region()

        m_page = await self.repo.get_setting("sync_movie_page", "1")
        t_page = await self.repo.get_setting("sync_tv_page", "1")
        self.state.movie_next_page = int(m_page) if m_page.isdigit() else 1
        self.state.tv_next_page = int(t_page) if t_page.isdigit() else 1
        self.state.last_sync_at = await self.repo.get_setting("last_sync_at", "")
        return await self.get_status()

    async def get_status(self) -> dict[str, Any]:
        catalog_stats = await self.repo.get_catalog_stats()
        limiters: dict[str, Any] = {
            "tmdb": self.tmdb.limiter.stats(),
        }
        if self.dtdd is not None:
            limiters["dtdd"] = self.dtdd.limiter.stats()
        if self.deeplinks is not None:
            wm_stats = self.deeplinks.watchmode_limiter.stats()
            wm_stats.update(self.deeplinks.watchmode_quota.stats())
            limiters["watchmode"] = wm_stats
            limiters["itunes"] = self.deeplinks.itunes.limiter.stats()

        return {
            "running": self.state.running,
            "paused": self.state.paused,
            "tmdb_configured": self.state.tmdb_configured,
            "watchmode_configured": self.state.watchmode_configured,
            "dtdd_configured": self.state.dtdd_configured,
            "region": self.state.region,
            "last_sync_at": self.state.last_sync_at,
            "last_error": self.state.last_error,
            "rate_limited_until": self.tmdb.limiter.blocked_until_iso or self.state.rate_limited_until,
            "movie_next_page": self.state.movie_next_page,
            "tv_next_page": self.state.tv_next_page,
            "items_synced_total": self.state.items_synced_total,
            "last_batch_count": self.state.last_batch_count,
            "request_interval_sec": self.settings.sync_request_interval_sec,
            "batch_interval_sec": self.settings.sync_batch_interval_sec,
            "limiters": limiters,
            "catalog": catalog_stats,
            "artwork_cache": self.artwork.stats(),
        }

    async def _tmdb_loop(self) -> None:
        await asyncio.sleep(2)
        while not self._stopping:
            wait_sec = max(10, self.settings.sync_batch_interval_sec)
            try:
                with background_sync_context():
                    await self.refresh_state_flags()
                    if self.state.tmdb_configured and not self.state.paused:
                        prev_m = self.state.movie_next_page
                        prev_t = self.state.tv_next_page
                        await self.sync_batch(pages=self.settings.sync_pages_per_batch)
                        if self.tmdb.limiter.is_blocked:
                            wait_sec = max(10, int(self.tmdb.limiter.seconds_until_unblocked()) + 2)
                        else:
                            wrapped = (self.state.movie_next_page <= prev_m and self.state.tv_next_page <= prev_t)
                            wait_sec = (
                                max(60, self.settings.sync_batch_interval_sec)
                                if wrapped
                                else max(2, self.settings.sync_active_interval_sec)
                            )
                    else:
                        wait_sec = 30
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("TMDB background loop error: %s", exc)
                self.state.last_error = str(exc)
                wait_sec = 30
            await asyncio.sleep(wait_sec)

    async def _dtdd_loop(self) -> None:
        await asyncio.sleep(4)
        while not self._stopping:
            wait_sec = 60
            try:
                with background_sync_context():
                    if not await self.is_paused() and await self.get_dtdd_key() and self.dtdd:
                        if self.dtdd.limiter.is_blocked:
                            wait_sec = max(10, int(self.dtdd.limiter.seconds_until_unblocked()) + 2)
                        else:
                            res = await self.enrich_dtdd_batch(limit=self.settings.dtdd_batch_size)
                            if self.dtdd.limiter.is_blocked:
                                wait_sec = max(10, int(self.dtdd.limiter.seconds_until_unblocked()) + 2)
                            elif res["titles_checked"] >= self.settings.dtdd_batch_size:
                                wait_sec = 3
                            elif res["titles_checked"] > 0:
                                wait_sec = 15
                            else:
                                wait_sec = 180
                    else:
                        wait_sec = 30
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("DTDD background loop error: %s", exc)
                wait_sec = 60
            await asyncio.sleep(wait_sec)

    async def _watchmode_loop(self) -> None:
        await asyncio.sleep(6)
        while not self._stopping:
            wait_sec = 120
            try:
                with background_sync_context():
                    if not await self.is_paused() and await self.get_watchmode_key() and self.deeplinks:
                        if self.deeplinks.watchmode_limiter.is_blocked:
                            wait_sec = max(15, int(self.deeplinks.watchmode_limiter.seconds_until_unblocked()) + 2)
                        elif not self.deeplinks.watchmode_quota.can_spend_background(2):
                            wait_sec = 1800
                        else:
                            res = await self.enrich_watchmode_batch(
                                limit=self.settings.watchmode_batch_size,
                                is_background=True,
                            )
                            if self.deeplinks.watchmode_limiter.is_blocked:
                                wait_sec = max(15, int(self.deeplinks.watchmode_limiter.seconds_until_unblocked()) + 2)
                            elif not self.deeplinks.watchmode_quota.can_spend_background(2):
                                wait_sec = 1800
                            elif res["titles_checked"] >= self.settings.watchmode_batch_size:
                                wait_sec = 5
                            elif res["titles_checked"] > 0:
                                wait_sec = 20
                            else:
                                wait_sec = 300
                    else:
                        wait_sec = 30
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Watchmode background loop error: %s", exc)
                wait_sec = 120
            await asyncio.sleep(wait_sec)

    async def _itunes_loop(self) -> None:
        await asyncio.sleep(8)
        while not self._stopping:
            wait_sec = 120
            try:
                with background_sync_context():
                    if not await self.is_paused() and self.deeplinks:
                        if self.deeplinks.itunes.limiter.is_blocked:
                            wait_sec = max(15, int(self.deeplinks.itunes.limiter.seconds_until_unblocked()) + 2)
                        else:
                            res = await self.enrich_itunes_batch(limit=self.settings.itunes_batch_size)
                            if self.deeplinks.itunes.limiter.is_blocked:
                                wait_sec = max(15, int(self.deeplinks.itunes.limiter.seconds_until_unblocked()) + 2)
                            elif res["titles_checked"] >= self.settings.itunes_batch_size:
                                wait_sec = 5
                            elif res["titles_checked"] > 0:
                                wait_sec = 30
                            else:
                                wait_sec = 300
                    else:
                        wait_sec = 30
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("iTunes background loop error: %s", exc)
                wait_sec = 120
            await asyncio.sleep(wait_sec)

    async def _hydrate_tmdb_discover_row(
        self,
        api_key: str,
        raw: dict[str, Any],
        media_type: str,
        region: str,
    ) -> bool:
        if self._stopping:
            return False
        item = self.tmdb.normalize_item(raw, media_type)
        if self.settings.sync_request_interval_sec > 0:
            await asyncio.sleep(self.settings.sync_request_interval_sec)
        try:
            detail_bundle = await self.tmdb.get_details(api_key, media_type, item["tmdb_id"], region)
            enriched = self.tmdb.normalize_item(detail_bundle["detail"], media_type, region=region)
            availability = detail_bundle["availability"]
        except RateLimitError:
            raise
        except Exception:
            enriched = item
            availability = None

        await self.repo.upsert_media_item(enriched, availability=availability, region=region)
        await self.artwork.warm("w342", enriched.get("poster_path"))
        return True

    async def sync_batch(self, pages: int = 10) -> dict[str, Any]:
        """Run one high-throughput adaptive TMDB sync batch across enabled household providers."""
        async with self._batch_lock:
            api_key = await self.get_tmdb_key()
            if not api_key:
                self.state.tmdb_configured = False
                return await self.get_status()

            if self.tmdb.limiter.is_blocked:
                self.state.rate_limited_until = self.tmdb.limiter.blocked_until_iso
                return await self.get_status()

            if self.state.rate_limited_until:
                until = datetime.fromisoformat(self.state.rate_limited_until)
                if datetime.now(timezone.utc) < until:
                    return await self.get_status()
                self.state.rate_limited_until = ""

            self.state.tmdb_configured = True
            self.state.running = True
            self.state.last_error = ""
            region = await self.get_watch_region()
            enabled_providers = await self.repo.get_enabled_provider_ids()
            tmdb_provider_ids = tmdb_ids_for_providers(enabled_providers)
            max_pages_cap = max(1, min(500, self.settings.sync_max_discover_pages))

            synced_count = 0
            try:
                for media_type in ("movie", "tv"):
                    page_key = "sync_movie_page" if media_type == "movie" else "sync_tv_page"
                    current_page = self.state.movie_next_page if media_type == "movie" else self.state.tv_next_page

                    for _ in range(max(1, pages)):
                        if self._stopping:
                            break
                        data = await self.tmdb.discover(
                            api_key,
                            media_type=media_type,
                            region=region,
                            tmdb_provider_ids=tmdb_provider_ids,
                            page=current_page,
                        )
                        results = data.get("results", [])
                        total_pages = min(int(data.get("total_pages") or 1), max_pages_cap)

                        if results:
                            tasks = [
                                self._hydrate_tmdb_discover_row(api_key, raw, media_type, region)
                                for raw in results
                            ]
                            outcomes = await asyncio.gather(*tasks, return_exceptions=True)
                            rate_err: RateLimitError | None = None
                            for outcome in outcomes:
                                if isinstance(outcome, RateLimitError):
                                    rate_err = outcome
                                elif outcome is True:
                                    synced_count += 1
                            if rate_err is not None:
                                raise rate_err

                        current_page = 1 if current_page >= total_pages else current_page + 1
                        await self.repo.set_setting(page_key, str(current_page))
                        if media_type == "movie":
                            self.state.movie_next_page = current_page
                        else:
                            self.state.tv_next_page = current_page

                        if current_page == 1:
                            break

                # Concurrently backfill certifications/rating reasons for previously synced items
                missing_advisories = await self.repo.list_items_needing_rating_enrichment(limit=120)
                if missing_advisories and not self._stopping:
                    async def _backfill_row(row: dict[str, Any]) -> None:
                        if self._stopping:
                            return
                        detail_bundle = await self.tmdb.get_details(api_key, row["media_type"], row["tmdb_id"], region)
                        enriched = self.tmdb.normalize_item(detail_bundle["detail"], row["media_type"], region=region)
                        await self.repo.upsert_media_item(enriched, availability=detail_bundle["availability"], region=region)

                    outcomes = await asyncio.gather(*(_backfill_row(r) for r in missing_advisories), return_exceptions=True)
                    for outcome in outcomes:
                        if isinstance(outcome, RateLimitError):
                            raise outcome

                self.state.items_synced_total += synced_count
                self.state.last_batch_count = synced_count
                now = utc_now_iso()
                self.state.last_sync_at = now
                await self.repo.set_setting("last_sync_at", now)
            except RateLimitError as exc:
                until = datetime.now(timezone.utc) + timedelta(seconds=max(5, exc.retry_after_sec))
                self.state.rate_limited_until = until.isoformat()
                self.state.last_error = str(exc)
            except Exception as exc:
                self.state.last_error = str(exc)
                logger.warning("Catalog sync batch failed: %s", exc)
            finally:
                self.state.running = False

            return await self.get_status()

    async def enrich_dtdd_item(
        self,
        media_item: dict[str, Any],
        *,
        dtdd_key: str | None = None,
    ) -> tuple[bool, list[str]]:
        """Fetch DTDD triggers once for a single title, merge advisories, and return (updated, reasons)."""
        if media_item.get("dtdd_checked_at"):
            return False, list(media_item.get("rating_reasons") or [])

        key = (dtdd_key if dtdd_key is not None else await self.get_dtdd_key()).strip()
        if not key or not self.dtdd:
            return False, list(media_item.get("rating_reasons") or [])

        imdb_id = (media_item.get("imdb_id") or "").strip()
        if not imdb_id:
            tmdb_key = await self.get_tmdb_key()
            if tmdb_key:
                try:
                    imdb_id = await self.tmdb.get_external_imdb_id(
                        tmdb_key,
                        media_item["media_type"],
                        media_item["tmdb_id"],
                    )
                except Exception as exc:
                    logger.debug("TMDB external_ids lookup skipped for %s: %s", media_item["id"], exc)

        reasons, matched_imdb = await self.dtdd.fetch_advisories(
            key,
            imdb_id=imdb_id,
            title=media_item["title"],
            year=media_item.get("release_year"),
            pause_sec=0.0,
        )
        before_set = {str(r).strip().lower() for r in (media_item.get("rating_reasons") or [])}
        merged = await self.repo.save_dtdd_advisories(
            media_item["id"],
            reasons,
            imdb_id=matched_imdb or imdb_id,
        )
        added_any = any(r.lower() not in before_set for r in merged)
        return added_any or bool(reasons), merged

    async def enrich_dtdd_batch(self, limit: int = 100) -> dict[str, Any]:
        """Concurrently backfill DTDD advisories up to DTDD's adaptive AIMD rate limit."""
        async with self._dtdd_lock:
            key = await self.get_dtdd_key()
            if not key or not self.dtdd or self.dtdd.limiter.is_blocked:
                return {"titles_checked": 0, "reasons_added": 0, "status": await self.get_status()}

            items = await self.repo.list_items_needing_dtdd_enrichment(limit=limit)
            if not items:
                return {"titles_checked": 0, "reasons_added": 0, "status": await self.get_status()}

            titles_checked = 0
            reasons_added = 0
            stop_on_429 = asyncio.Event()
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            for item in items:
                queue.put_nowait(item)

            worker_count = min(len(items), max(1, self.dtdd.limiter.concurrency))

            async def _worker() -> None:
                nonlocal titles_checked, reasons_added
                while not self._stopping and not stop_on_429.is_set():
                    if not self.dtdd or self.dtdd.limiter.is_blocked:
                        return
                    try:
                        item = queue.get_nowait()
                    except asyncio.QueueEmpty:
                        return
                    try:
                        before_len = len(item.get("rating_reasons") or [])
                        _, merged = await self.enrich_dtdd_item(item, dtdd_key=key)
                        titles_checked += 1
                        reasons_added += max(0, len(merged) - before_len)
                    except DtddRateLimitError as exc:
                        stop_on_429.set()
                        logger.warning(
                            "DTDD rate limit hit (%ss); AIMD throttled to %.2f req/s",
                            exc.retry_after_sec,
                            self.dtdd.limiter.current_rps,
                        )
                        return
                    except Exception as exc:
                        logger.debug("DTDD enrichment skipped for %s: %s", item["id"], exc)

            await asyncio.gather(*(_worker() for _ in range(worker_count)))

            return {
                "titles_checked": titles_checked,
                "reasons_added": reasons_added,
                "status": await self.get_status(),
            }

    async def enrich_watchmode_batch(self, limit: int = 100, *, is_background: bool = False) -> dict[str, Any]:
        """Concurrently cache Watchmode deep links up to Watchmode's live header quota & rate limit."""
        async with self._watchmode_lock:
            if not self.deeplinks or not await self.get_watchmode_key():
                return {"titles_checked": 0, "links_saved": 0, "status": await self.get_status()}
            if self.deeplinks.watchmode_limiter.is_blocked:
                return {"titles_checked": 0, "links_saved": 0, "status": await self.get_status()}
            if is_background and not self.deeplinks.watchmode_quota.can_spend_background(2):
                return {"titles_checked": 0, "links_saved": 0, "status": await self.get_status()}

            region = await self.get_watch_region()
            items = await self.repo.list_items_needing_watchmode_links(limit=limit)
            if not items:
                return {"titles_checked": 0, "links_saved": 0, "status": await self.get_status()}

            titles_checked = 0
            links_saved = 0
            stop_event = asyncio.Event()
            queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            for item in items:
                queue.put_nowait(item)

            worker_count = min(len(items), max(1, self.deeplinks.watchmode_limiter.concurrency))

            async def _worker() -> None:
                nonlocal titles_checked, links_saved
                while not self._stopping and not stop_event.is_set():
                    if not self.deeplinks or self.deeplinks.watchmode_limiter.is_blocked:
                        return
                    if is_background and not self.deeplinks.watchmode_quota.can_spend_background(2):
                        stop_event.set()
                        return
                    try:
                        item = queue.get_nowait()
                    except asyncio.QueueEmpty:
                        return
                    try:
                        resolved = await self.deeplinks.ensure_watchmode_links_cached(
                            item,
                            region,
                            is_background=is_background,
                            include_apple_tv_fallback=False,
                            raise_on_rate_limit=True,
                        )
                        titles_checked += 1
                        links_saved += len(resolved)
                    except WatchmodeRateLimitError as exc:
                        stop_event.set()
                        logger.info("Watchmode batch paused cleanly: %s", exc)
                        return
                    except Exception as exc:
                        logger.debug("Watchmode enrichment skipped for %s: %s", item["id"], exc)

            await asyncio.gather(*(_worker() for _ in range(worker_count)))

            return {
                "titles_checked": titles_checked,
                "links_saved": links_saved,
                "status": await self.get_status(),
            }

    async def enrich_itunes_batch(self, limit: int = 40) -> dict[str, Any]:
        """Pre-cache Apple TV Hub deep links via iTunes Search paced right at Apple's ~20 calls/min ceiling."""
        async with self._itunes_lock:
            if not self.deeplinks or self.deeplinks.itunes.limiter.is_blocked:
                return {"titles_checked": 0, "links_saved": 0, "status": await self.get_status()}

            region = await self.get_watch_region()
            items = await self.repo.list_items_needing_apple_tv_links(limit=limit, region=region)
            titles_checked = 0
            links_saved = 0
            for item in items:
                if self._stopping or self.deeplinks.itunes.limiter.is_blocked:
                    break
                try:
                    apple_url = await self.deeplinks.itunes.resolve_apple_tv_url(
                        item["title"],
                        item["media_type"],
                        year=item.get("release_year"),
                        region=region,
                        raise_on_rate_limit=True,
                    )
                    if apple_url and apple_url.rstrip("/") != "https://tv.apple.com":
                        await self.repo.save_deep_link("apple_tv", item["id"], apple_url, "itunes_direct")
                        links_saved += 1
                    await self.repo.mark_itunes_checked(item["id"])
                    titles_checked += 1
                except ITunesRateLimitError as exc:
                    logger.warning("iTunes rate limit hit (%ss); pausing iTunes pre-cache", exc.retry_after_sec)
                    break
                except Exception as exc:
                    logger.debug("iTunes lookup skipped for %s: %s", item["id"], exc)

            return {
                "titles_checked": titles_checked,
                "links_saved": links_saved,
                "status": await self.get_status(),
            }

    async def hydrate_item_fully(
        self,
        media_ref: dict[str, Any],
        *,
        region: str = "US",
        deeplinks: Any = None,
        include_tv_season: bool = True,
        include_dtdd: bool = True,
        force_tmdb_details: bool = False,
    ) -> dict[str, Any]:
        """Hydrate one title completely: TMDB details/providers, artwork, TV S1 episodes, deep links, and DTDD advisories."""
        media_id = media_ref["id"]
        media_type = media_ref["media_type"]
        tmdb_id = int(media_ref["tmdb_id"])

        item = await self.repo.get_media_detail(media_id, region=region)
        tmdb_key = await self.get_tmdb_key()
        needs_tmdb_enrich = (
            item is None
            or force_tmdb_details
            or not item.get("content_rating")
            or (media_type == "tv" and not item.get("number_of_seasons"))
            or (media_type == "movie" and not item.get("runtime_minutes"))
            or (not (item.get("imdb_id") or "").strip() and not item.get("dtdd_checked_at"))
        )

        if tmdb_key and needs_tmdb_enrich:
            try:
                bundle = await self.tmdb.get_details(tmdb_key, media_type, tmdb_id, region)
                enriched = self.tmdb.normalize_item(bundle["detail"], media_type, region=region)
                await self.repo.upsert_media_item(enriched, availability=bundle["availability"], region=region)
                item = await self.repo.get_media_detail(media_id, region=region) or item
            except Exception as exc:
                logger.debug("TMDB detail hydration failed for %s: %s", media_id, exc)

        if item is None:
            await self.repo.upsert_media_item(media_ref, availability=None, region=region)
            item = await self.repo.get_media_detail(media_id, region=region) or media_ref

        interactive = not is_background_task()
        step_timeout = 5.0 if interactive else None

        async def _warm_season() -> bool:
            if include_tv_season and media_type == "tv" and tmdb_key:
                try:
                    existing_eps = await self.repo.get_episodes(media_id, 1)
                    if not existing_eps:
                        episodes = await self.tmdb.get_season(tmdb_key, tmdb_id, 1)
                        if episodes:
                            await self.repo.upsert_episodes(media_id, episodes)
                except Exception as exc:
                    logger.debug("Season 1 episode hydration skipped for %s: %s", media_id, exc)
            return False

        async def _warm_links() -> bool:
            if deeplinks is None:
                return False
            updated = False
            if not item.get("watchmode_checked_at"):
                resolved = await deeplinks.ensure_watchmode_links_cached(item, region)
                if resolved:
                    updated = True
            needs_apple_hub = any(
                (prov := PROVIDER_BY_ID.get(o["provider_id"])) and prov.prefer_apple_tv_hub
                for o in item.get("providers", [])
            )
            apple_cached = item.get("deep_links", {}).get("apple_tv")
            if needs_apple_hub and (not apple_cached or apple_cached["url"].rstrip("/") == "https://tv.apple.com"):
                if await deeplinks.resolve_apple_tv_hub_url(item, region):
                    updated = True
            return updated

        async def _warm_dtdd() -> bool:
            if not (include_dtdd and not item.get("dtdd_checked_at") and await self.get_dtdd_key()):
                return False
            try:
                updated_dtdd, _ = await self.enrich_dtdd_item(item)
                return bool(updated_dtdd)
            except Exception as exc:
                logger.debug("DTDD hydration skipped for %s: %s", media_id, exc)
                return False

        async def _bounded(coro: Any) -> Any:
            if step_timeout is None:
                return await coro
            return await asyncio.wait_for(coro, timeout=step_timeout)

        tasks = [
            _bounded(self.artwork.warm("w342", item.get("poster_path"))),
            _bounded(self.artwork.warm("w780", item.get("backdrop_path"))),
            _bounded(_warm_season()),
            _bounded(_warm_links()),
            _bounded(_warm_dtdd()),
        ]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)
        changed_links = any(res is True for res in outcomes)

        if changed_links:
            item = await self.repo.get_media_detail(media_id, region=region) or item

        return item

    async def ingest_search_results(
        self,
        api_key: str,
        query: str,
        region: str,
        *,
        media_type: str | None = None,
        deeplinks: Any = None,
        full_hydrate_limit: int = 3,
    ) -> list[dict[str, Any]]:
        """Run live TMDB search (movie, tv, or multi), fully hydrate top missing matches into SQLite, and return items."""
        payload = await self.tmdb.search(api_key, query, media_type=media_type, page=1)
        clean_q = " ".join(query.strip().lower().split())

        candidates: list[tuple[dict[str, Any], int]] = []
        seen_ids: set[str] = set()
        for raw in payload.get("results", []):
            mtype = media_type if media_type in {"movie", "tv"} else raw.get("media_type")
            if mtype not in {"movie", "tv"}:
                continue
            item = self.tmdb.normalize_item(raw, mtype)
            if item["id"] in seen_ids:
                continue
            seen_ids.add(item["id"])
            title_norm = " ".join((item.get("title") or "").strip().lower().split())
            exact_rank = 0 if title_norm == clean_q else (1 if clean_q and title_norm.startswith(clean_q) else 2)
            candidates.append((item, exact_rank))

        candidates.sort(key=lambda pair: pair[1])
        has_dtdd = bool(await self.get_dtdd_key())

        out: list[dict[str, Any]] = []
        full_hydrated = 0
        for idx, (item, _) in enumerate(candidates):
            existing = await self.repo.get_media_detail(item["id"], region=region)
            needs_full = (
                existing is None
                or (deeplinks is not None and not existing.get("watchmode_checked_at"))
                or (has_dtdd and not existing.get("dtdd_checked_at"))
            )

            if full_hydrated < full_hydrate_limit and (idx < full_hydrate_limit or needs_full):
                hydrated = await self.hydrate_item_fully(
                    item,
                    region=region,
                    deeplinks=deeplinks,
                    include_tv_season=True,
                    include_dtdd=True,
                )
                full_hydrated += 1
            elif idx < 10:
                hydrated = await self.hydrate_item_fully(
                    item,
                    region=region,
                    deeplinks=None,
                    include_tv_season=False,
                    include_dtdd=False,
                )
            else:
                if existing is None:
                    await self.repo.upsert_media_item(item, availability=None, region=region)
                hydrated = await self.repo.get_media_detail(item["id"], region=region) or item

            if hydrated:
                out.append(hydrated)
        return out
