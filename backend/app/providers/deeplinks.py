"""3-tier tvOS deep-link resolver & launcher with per-device missing-app preflight guard."""

from __future__ import annotations

import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from ..atv.manager import DeviceManager
from ..catalog.itunes import AppleITunesClient
from ..catalog.rate_limiter import AsyncRateLimiter, MonthlyQuotaTracker, is_background_task
from ..db.repository import DatabaseRepository
from .registry import PROVIDER_BY_ID, app_store_url_for_provider, provider_for_watchmode_id

logger = logging.getLogger(__name__)


class WatchmodeRateLimitError(RuntimeError):
    """Raised when Watchmode returns HTTP 429 or monthly credit quota hits the interactive reserve."""

    def __init__(self, retry_after_sec: int = 300, *, quota_exhausted: bool = False) -> None:
        msg = (
            "Watchmode monthly credit quota reached interactive reserve"
            if quota_exhausted
            else f"Watchmode rate limit requested retry after {retry_after_sec}s"
        )
        super().__init__(msg)
        self.retry_after_sec = retry_after_sec
        self.quota_exhausted = quota_exhausted

_URL_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://\S+$")
_DIRECT_DEEP_LINK_TIERS = frozenset({"watchmode_direct", "manual_verified"})


def _is_valid_watch_url(candidate: Any) -> str | None:
    """Validate that a returned deep link is an actual content URL rather than a root page or plan notice."""
    if not isinstance(candidate, str):
        return None
    clean = candidate.strip()
    if not _URL_SCHEME_RE.match(clean):
        return None
    parsed = urlparse(clean)
    if parsed.scheme.lower() in {"http", "https"} and not parsed.path.strip("/") and not parsed.query:
        return None
    return clean


class MissingAppError(Exception):
    """Raised when the selected Apple TV does not have the requested streaming provider installed."""

    def __init__(
        self,
        *,
        device_id: str,
        device_name: str,
        provider_id: str,
        provider_name: str,
        app_store_url: str,
    ) -> None:
        super().__init__(
            f"{provider_name} is not installed on {device_name}. Please install and sign into it first."
        )
        self.device_id = device_id
        self.device_name = device_name
        self.provider_id = provider_id
        self.provider_name = provider_name
        self.app_store_url = app_store_url


class DeepLinkLauncher:
    """Resolves content deep links across 3 tiers and enforces per-device app availability."""

    def __init__(
        self,
        repo: DatabaseRepository,
        devices: DeviceManager,
        itunes: AppleITunesClient,
        watchmode_base_url: str = "https://api.watchmode.com/v1",
        watchmode_limiter: AsyncRateLimiter | None = None,
        watchmode_quota: MonthlyQuotaTracker | None = None,
    ) -> None:
        self.repo = repo
        self.devices = devices
        self.itunes = itunes
        self.watchmode_base_url = watchmode_base_url.rstrip("/")
        self.watchmode_limiter = watchmode_limiter or AsyncRateLimiter(
            "watchmode", max_rps=10.0, min_rps=1.0, concurrency=4
        )
        self.watchmode_quota = watchmode_quota or MonthlyQuotaTracker(reserve_credits=40)
        self._quota_loaded = False
        self._http = httpx.AsyncClient(
            timeout=12.0,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _ensure_quota_loaded(self) -> None:
        if self._quota_loaded:
            return
        self._quota_loaded = True
        raw = await self.repo.get_setting("watchmode_quota_json", "")
        if raw:
            try:
                self.watchmode_quota.load_snapshot(json.loads(raw))
            except ValueError:
                pass

    async def _persist_quota(self) -> None:
        try:
            await self.repo.set_setting("watchmode_quota_json", json.dumps(self.watchmode_quota.stats()))
        except Exception:
            pass

    async def ensure_watchmode_links_cached(
        self,
        media_item: dict[str, Any],
        region: str,
        *,
        is_background: bool = False,
        include_apple_tv_fallback: bool = True,
        raise_on_rate_limit: bool = False,
    ) -> dict[str, str]:
        """Fetch Watchmode sources once for a title and persist all matched provider URLs in SQLite."""
        media_id = media_item["id"]
        if media_item.get("watchmode_checked_at"):
            return {}

        watchmode_key = (await self.repo.get_setting("watchmode_api_key", "")).strip()
        if not watchmode_key:
            return {}

        await self._ensure_quota_loaded()
        bg_effective = is_background or is_background_task()
        if bg_effective and not self.watchmode_quota.can_spend_background(2):
            if raise_on_rate_limit:
                raise WatchmodeRateLimitError(retry_after_sec=3600, quota_exhausted=True)
            return {}
        if not bg_effective and not raise_on_rate_limit and self.watchmode_limiter.is_blocked:
            return {}

        search_field = "tmdb_movie_id" if media_item["media_type"] == "movie" else "tmdb_tv_id"
        tmdb_val = str(media_item["tmdb_id"])
        cached_urls: dict[str, str] = {}
        wait_cap = None if bg_effective else 3.0

        try:
            async with self.watchmode_limiter.acquire(background=bg_effective, max_wait_sec=wait_cap):
                search_resp = await self._http.get(
                    f"{self.watchmode_base_url}/search/",
                    params={
                        "apiKey": watchmode_key,
                        "search_field": search_field,
                        "search_value": tmdb_val,
                    },
                )
            if self.watchmode_quota.update_from_headers(search_resp.headers):
                await self._persist_quota()
            if search_resp.status_code == 429:
                retry_after = int(search_resp.headers.get("Retry-After", "300") or 300)
                self.watchmode_limiter.record_rate_limit(retry_after)
                if raise_on_rate_limit:
                    raise WatchmodeRateLimitError(retry_after_sec=retry_after)
                return {}
            if search_resp.status_code != 200:
                logger.warning(
                    "Watchmode search HTTP %s for %s=%s",
                    search_resp.status_code,
                    search_field,
                    tmdb_val,
                )
                return {}
            self.watchmode_limiter.record_success()

            titles = search_resp.json().get("title_results") or []
            if not titles or not titles[0].get("id"):
                await self.repo.mark_watchmode_checked(media_id)
                return {}

            wm_id = titles[0]["id"]
            async with self.watchmode_limiter.acquire(background=bg_effective, max_wait_sec=wait_cap):
                sources_resp = await self._http.get(
                    f"{self.watchmode_base_url}/title/{wm_id}/sources/",
                    params={"apiKey": watchmode_key, "regions": region.upper()},
                )
            if self.watchmode_quota.update_from_headers(sources_resp.headers):
                await self._persist_quota()
            if sources_resp.status_code == 429:
                retry_after = int(sources_resp.headers.get("Retry-After", "300") or 300)
                self.watchmode_limiter.record_rate_limit(retry_after)
                if raise_on_rate_limit:
                    raise WatchmodeRateLimitError(retry_after_sec=retry_after)
                return {}
            if sources_resp.status_code != 200:
                logger.warning("Watchmode sources HTTP %s for wm_id=%s", sources_resp.status_code, wm_id)
                return {}
            self.watchmode_limiter.record_success()

            # Prefer subscription/free offers over rent/buy links when multiple exist per provider
            type_priority = {"sub": 0, "free": 1, "tve": 2, "rent": 3, "buy": 4}
            sources_sorted = sorted(
                sources_resp.json(),
                key=lambda s: type_priority.get(str(s.get("type") or "").lower(), 5),
            )

            for src in sources_sorted:
                pid = provider_for_watchmode_id(int(src.get("source_id", -1)))
                if not pid or pid in cached_urls:
                    continue

                url = (
                    _is_valid_watch_url(src.get("tvos_url"))
                    or _is_valid_watch_url(src.get("ios_url"))
                    or _is_valid_watch_url(src.get("web_url"))
                )
                if not url:
                    continue

                tier = (
                    "watchmode_direct"
                    if (_is_valid_watch_url(src.get("tvos_url")) or _is_valid_watch_url(src.get("ios_url")))
                    else "watchmode_web_url"
                )
                await self.repo.save_deep_link(pid, media_id, url, tier)
                cached_urls[pid] = url

            if include_apple_tv_fallback and "apple_tv" not in cached_urls:
                apple_url = await self.resolve_apple_tv_hub_url(media_item, region)
                if apple_url:
                    cached_urls["apple_tv"] = apple_url

            await self.repo.mark_watchmode_checked(media_id)
        except WatchmodeRateLimitError:
            raise
        except Exception as exc:
            logger.warning("Watchmode lookup error for %s/%s: %s", media_item["media_type"], tmdb_val, exc)

        return cached_urls

    async def _get_best_cached_link(
        self,
        provider_id: str,
        media_id: str,
        season_number: int = 0,
        episode_number: int = 0,
    ) -> dict[str, Any] | None:
        """Return the highest-specificity valid cached deep link for a movie, show, or episode."""
        if not media_id:
            return None
        cached = await self.repo.get_deep_link(provider_id, media_id, season_number, episode_number)
        if cached and _is_valid_watch_url(cached.get("url")):
            return cached
        if season_number or episode_number:
            show_cached = await self.repo.get_deep_link(provider_id, media_id, 0, 0)
            if show_cached and _is_valid_watch_url(show_cached.get("url")):
                return show_cached
        return None

    async def resolve_apple_tv_hub_url(
        self,
        media_item: dict[str, Any] | None,
        region: str = "US",
        *,
        season_number: int = 0,
        episode_number: int = 0,
    ) -> str | None:
        """Return a cached or iTunes-resolved Apple TV URL for launching inside the Apple TV hub."""
        if not media_item:
            return None
        media_id = media_item["id"]
        cached = await self._get_best_cached_link("apple_tv", media_id, season_number, episode_number)
        if cached:
            return cached["url"]

        apple_url = await self.itunes.resolve_apple_tv_url(
            media_item["title"],
            media_item["media_type"],
            year=media_item.get("release_year"),
            region=region,
        )
        valid_apple_url = _is_valid_watch_url(apple_url)
        if valid_apple_url:
            await self.repo.save_deep_link("apple_tv", media_id, valid_apple_url, "itunes_direct")
            return valid_apple_url
        return None

    async def resolve_launch_target(
        self,
        *,
        media_item: dict[str, Any] | None,
        provider_id: str,
        installed_bundle_id: str,
        season_number: int = 0,
        episode_number: int = 0,
        region: str = "US",
        youtube_video_id: str | None = None,
    ) -> tuple[str, str]:
        """Return (launch_target, resolution_tier) across direct, Apple TV hub, and app-launch tiers."""
        if provider_id == "youtube" and youtube_video_id:
            return f"youtube://watch?v={youtube_video_id}", "direct_youtube"

        provider = PROVIDER_BY_ID.get(provider_id)
        media_id = media_item["id"] if media_item else ""

        # 1. Exact/cached direct native or manually verified deep link takes precedence over hub routing
        cached = await self._get_best_cached_link(provider_id, media_id, season_number, episode_number)
        if cached and cached["resolution_tier"] in _DIRECT_DEEP_LINK_TIERS:
            return cached["url"], f"cached_{cached['resolution_tier']}"

        # 2. On-demand Watchmode + Apple TV hub resolution (caches all provider links for this title at once)
        if media_item and not media_item.get("watchmode_checked_at"):
            await self.ensure_watchmode_links_cached(media_item, region)
            cached = await self._get_best_cached_link(provider_id, media_id, season_number, episode_number)
            if cached and cached["resolution_tier"] in _DIRECT_DEEP_LINK_TIERS:
                return cached["url"], cached["resolution_tier"]

        # 3. Prefer opening inside the Apple TV app when provider web links only open home screens
        if provider and provider.prefer_apple_tv_hub and media_item:
            apple_hub_url = await self.resolve_apple_tv_hub_url(
                media_item,
                region,
                season_number=season_number,
                episode_number=episode_number,
            )
            if apple_hub_url:
                return apple_hub_url, "apple_tv_hub"

        # 4. Providers whose web_url only opens home screen get clean app launch + TV keyboard search prompt
        if (
            provider
            and provider.app_launch_only_on_web_url
            and cached
            and cached["resolution_tier"] == "watchmode_web_url"
        ):
            return installed_bundle_id, "app_launch_fallback"

        # 5. Working direct cached URL (Disney+, Prime Video, Tubi, Pluto TV, Apple TV, etc.)
        if cached:
            return cached["url"], f"cached_{cached['resolution_tier']}"

        # 6. Free zero-key Apple iTunes lookup fallback for Apple TV
        if media_item and provider_id == "apple_tv":
            apple_url = await self.resolve_apple_tv_hub_url(
                media_item,
                region,
                season_number=season_number,
                episode_number=episode_number,
            )
            if apple_url:
                return apple_url, "itunes_direct"

        # 7. Clean app-launch fallback (launches provider app + exposes 1-click "Type Title on TV")
        return installed_bundle_id, "app_launch_fallback"

    async def launch_media(
        self,
        *,
        device_id: str,
        provider_id: str,
        media_id: str = "",
        title: str = "",
        subtitle: str = "",
        media_type: str = "movie",
        season_number: int = 0,
        episode_number: int = 0,
        youtube_video_id: str | None = None,
        region: str = "US",
        skip_app_check: bool = False,
    ) -> dict[str, Any]:
        provider = PROVIDER_BY_ID.get(provider_id)
        if not provider:
            raise ValueError(f"Unsupported provider '{provider_id}'.")

        dev = await self.repo.get_device(device_id)
        if not dev:
            raise ValueError(f"Apple TV '{device_id}' not found.")

        supports_apps = "app_list" in dev["capabilities"]
        installed_row = await self.repo.get_installed_bundle_for_provider(device_id, provider_id)

        if supports_apps and not installed_row and not skip_app_check:
            raise MissingAppError(
                device_id=device_id,
                device_name=dev["name"],
                provider_id=provider_id,
                provider_name=provider.name,
                app_store_url=app_store_url_for_provider(provider_id),
            )

        installed_bundle_id = (
            installed_row["bundle_id"] if installed_row else provider.bundle_ids[0]
        )

        media_item = await self.repo.get_media_detail(media_id, region=region) if media_id else None
        resolved_title = title or (media_item["title"] if media_item else provider.name)

        launch_target, tier = await self.resolve_launch_target(
            media_item=media_item,
            provider_id=provider_id,
            installed_bundle_id=installed_bundle_id,
            season_number=season_number,
            episode_number=episode_number,
            region=region,
            youtube_video_id=youtube_video_id,
        )

        try:
            snapshot = await self.devices.launch_target(device_id, launch_target)
        except Exception as exc:
            if launch_target == installed_bundle_id:
                raise
            logger.warning(
                "Direct deep link '%s' rejected by %s (%s); falling back to %s",
                launch_target,
                dev["name"],
                exc,
                installed_bundle_id,
            )
            launch_target = installed_bundle_id
            tier = "app_launch_fallback"
            snapshot = await self.devices.launch_target(device_id, installed_bundle_id)

        await self.repo.record_play_history(
            device_id=device_id,
            device_name=dev["name"],
            media_type="youtube" if youtube_video_id else media_type,
            media_id=media_id or (f"yt:{youtube_video_id}" if youtube_video_id else provider_id),
            title=resolved_title,
            subtitle=subtitle,
            provider_id=provider_id,
            launch_url=launch_target,
            launch_method=tier,
        )

        return {
            "ok": True,
            "device_id": device_id,
            "device_name": dev["name"],
            "provider_id": provider_id,
            "provider_name": provider.name,
            "launch_target": launch_target,
            "launch_method": tier,
            "fallback_search_text": resolved_title if tier == "app_launch_fallback" else "",
            "status": snapshot.to_dict(),
        }
