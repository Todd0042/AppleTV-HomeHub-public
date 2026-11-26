"""Public iTunes / Apple TV Search adapter for direct Apple TV & Purchased Library deep links."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from .rate_limiter import AsyncRateLimiter, is_background_task

logger = logging.getLogger(__name__)


class ITunesRateLimitError(RuntimeError):
    """Raised when Apple's iTunes Search API returns HTTP 429 (approx. 20 calls/min limit)."""

    def __init__(self, retry_after_sec: int = 60) -> None:
        super().__init__(f"iTunes Search rate limit requested retry after {retry_after_sec}s")
        self.retry_after_sec = retry_after_sec


class AppleITunesClient:
    """Resolves Movies and TV Shows to Apple TV universal/deep-link URLs paced to Apple's ~20/min limit."""

    def __init__(
        self,
        base_url: str = "https://itunes.apple.com",
        limiter: AsyncRateLimiter | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        # Apple's documented ceiling is ~20 calls/min -> 0.31 req/s (~18.6/min) with concurrency 1
        self.limiter = limiter or AsyncRateLimiter("itunes", max_rps=0.31, min_rps=0.1, concurrency=1)
        self._client = httpx.AsyncClient(timeout=10.0)

    async def close(self) -> None:
        await self._client.aclose()

    async def resolve_apple_tv_url(
        self,
        title: str,
        media_type: str,
        year: int | None = None,
        region: str = "US",
        *,
        raise_on_rate_limit: bool = False,
    ) -> str | None:
        entity = "movie" if media_type == "movie" else "tvSeason"
        bg = is_background_task()
        if not bg and not raise_on_rate_limit and self.limiter.is_blocked:
            return None
        try:
            async with self.limiter.acquire(max_wait_sec=None if bg else 3.5):
                resp = await self._client.get(
                    f"{self.base_url}/search",
                    params={
                        "term": title,
                        "country": region.upper(),
                        "media": "movie" if media_type == "movie" else "tvShow",
                        "entity": entity,
                        "limit": 8,
                    },
                )
            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", "60") or 60)
                self.limiter.record_rate_limit(retry_after)
                if raise_on_rate_limit:
                    raise ITunesRateLimitError(retry_after_sec=retry_after)
                return None
            if resp.status_code != 200:
                return None
            self.limiter.record_success()
            results: list[dict[str, Any]] = resp.json().get("results", [])
        except ITunesRateLimitError:
            raise
        except Exception as exc:
            logger.debug("iTunes lookup failed for %s: %s", title, exc)
            return None

        norm_target = title.strip().lower()
        best_url: str | None = None
        for row in results:
            name = (row.get("trackName") or row.get("collectionName") or "").strip().lower()
            release = str(row.get("releaseDate") or "")
            row_year = int(release[:4]) if len(release) >= 4 and release[:4].isdigit() else None
            url = row.get("trackViewUrl") or row.get("collectionViewUrl")
            if not url:
                continue
            if name == norm_target and (year is None or row_year is None or abs(year - row_year) <= 1):
                return url
            if best_url is None and (norm_target in name or name in norm_target):
                best_url = url
        return best_url
