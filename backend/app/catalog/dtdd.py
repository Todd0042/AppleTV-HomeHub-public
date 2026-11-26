"""Polite async client for DoesTheDogDie (DTDD) content-advisory enrichment."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from .rate_limiter import AsyncRateLimiter, is_background_task

logger = logging.getLogger(__name__)

_DTDD_TOPIC_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Nudity", ("nudity", "nude", "topless", "full frontal", "bare butt", "genital")),
    ("Sexual Content", ("sexual", "sex scene", "erotic", "orgasm", "stripper", "brothel")),
    ("Violence", (
        "violence",
        "gore",
        "gory",
        "blood",
        "torture",
        "murder",
        "gun",
        "shoot",
        "stab",
        "decapitat",
        "brutal",
        "strangl",
        "mutilat",
        "breaks a bone",
        "child abuse",
        "animal abuse",
        "animal cruelty",
        "domestic abuse",
        "physical abuse",
        "combat",
        "assault",
    )),
    ("Language", ("profanity", "language", "swearing", "curse", "f-word", "slur", "vulgar")),
    (
        "Substance Use",
        (
            "drug",
            "alcohol",
            "smoking",
            "cigarette",
            "marijuana",
            "weed",
            "cocaine",
            "heroin",
            "addict",
            "overdose",
            "substance",
        ),
    ),
    ("Suggestive Dialogue", ("suggestive", "innuendo", "sexual humor", "raunchy", "lewd", "crude humor")),
    (
        "Horror / Intense",
        (
            "jump scare",
            "jumpscare",
            "horror",
            "scary",
            "frightening",
            "flash",
            "strobe",
            "claustrophob",
            "possession",
            "demon",
            "ghost",
            "nightmare",
        ),
    ),
    ("Gambling", ("gambl", "casino", "poker", "betting")),
)


class DtddRateLimitError(RuntimeError):
    """Raised when DoesTheDogDie asks the client to slow down via HTTP 429."""

    def __init__(self, retry_after_sec: int = 60) -> None:
        super().__init__(f"DoesTheDogDie rate limit requested retry after {retry_after_sec}s")
        self.retry_after_sec = retry_after_sec


def _map_dtdd_topic(topic_name: str, category_name: str = "") -> str | None:
    """Map a DTDD trigger topic onto AppleTV-HomeHub's canonical advisory categories."""
    combined = f"{topic_name} {category_name}".strip().lower()
    if not combined:
        return None
    for canonical, needles in _DTDD_TOPIC_RULES:
        if any(needle in combined for needle in needles):
            return canonical
    return None


def _topic_confirmed(yes_sum: int, no_sum: int) -> bool:
    """Return True when community votes clearly confirm the advisory applies."""
    total = yes_sum + no_sum
    if yes_sum < 2 or yes_sum <= no_sum or total <= 0:
        return False
    return (yes_sum / total) >= 0.55


class DtddClient:
    """Async REST client for DoesTheDogDie content trigger lookup and vote aggregation."""

    def __init__(
        self,
        base_url: str = "https://www.doesthedogdie.com",
        limiter: AsyncRateLimiter | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter or AsyncRateLimiter("dtdd", max_rps=6.0, min_rps=0.5, concurrency=4)
        self._client = httpx.AsyncClient(
            timeout=12.0,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
            headers={
                "Accept": "application/json",
                "User-Agent": "AppleTV-HomeHub/0.2 (LAN household controller)",
            },
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def _get(self, api_key: str, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        token = api_key.strip()
        if not token:
            raise ValueError("DoesTheDogDie API key is not configured.")
        bg = is_background_task()
        if not bg and self.limiter.is_blocked:
            raise DtddRateLimitError(retry_after_sec=max(1, int(self.limiter.seconds_until_unblocked())))
        try:
            async with self.limiter.acquire(max_wait_sec=None if bg else 3.0):
                resp = await self._client.get(
                    f"{self.base_url}{path}",
                    params=params,
                    headers={"X-API-KEY": token},
                )
        except TimeoutError:
            raise DtddRateLimitError(retry_after_sec=max(1, int(self.limiter.seconds_until_unblocked() or 5)))
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", "30") or 30)
            self.limiter.record_rate_limit(retry_after)
            raise DtddRateLimitError(retry_after_sec=retry_after)
        resp.raise_for_status()
        self.limiter.record_success()
        return resp.json()

    @staticmethod
    def _pick_match(
        items: list[dict[str, Any]],
        *,
        imdb_id: str,
        title: str,
        year: int | None,
    ) -> dict[str, Any] | None:
        if not items:
            return None
        clean_imdb = imdb_id.strip().lower()
        if clean_imdb:
            for item in items:
                if str(item.get("imdbId") or "").strip().lower() == clean_imdb:
                    return item

        clean_title = title.strip().lower()
        for item in items:
            name = str(item.get("name") or "").strip().lower()
            if clean_title and name == clean_title:
                if year is None:
                    return item
                item_year = item.get("releaseYear")
                if item_year is None or abs(int(item_year) - year) <= 1:
                    return item
        return items[0] if clean_imdb and len(items) == 1 else None

    async def fetch_advisories(
        self,
        api_key: str,
        *,
        imdb_id: str = "",
        title: str = "",
        year: int | None = None,
        pause_sec: float = 0.0,
    ) -> tuple[list[str], str]:
        """Look up a title on DTDD and return confirmed canonical rating reasons plus matched IMDb ID."""
        params: dict[str, Any] = {"imdb": imdb_id.strip()} if imdb_id.strip() else {"q": title.strip()}
        search_data = await self._get(api_key, "/dddsearch", params=params)
        items = search_data.get("items") or []
        match = self._pick_match(items, imdb_id=imdb_id, title=title, year=year)

        if not match and imdb_id.strip() and title.strip():
            if pause_sec > 0:
                await asyncio.sleep(pause_sec)
            search_data = await self._get(api_key, "/dddsearch", params={"q": title.strip()})
            match = self._pick_match(search_data.get("items") or [], imdb_id=imdb_id, title=title, year=year)

        if not match or not match.get("id"):
            return [], imdb_id.strip()

        if pause_sec > 0:
            await asyncio.sleep(pause_sec)

        detail_data = await self._get(
            api_key,
            f"/media/{match['id']}",
            params={"index1": -1, "index2": -1},
        )
        matched_imdb = str(match.get("imdbId") or imdb_id or "").strip()

        confirmed_reasons: list[str] = []
        for stat in detail_data.get("topicItemStats") or []:
            yes_sum = int(stat.get("yesSum") or 0)
            no_sum = int(stat.get("noSum") or 0)
            if not _topic_confirmed(yes_sum, no_sum):
                continue
            topic = stat.get("topic") or {}
            category = topic.get("TopicCategory") or topic.get("category") or {}
            canonical = _map_dtdd_topic(str(topic.get("name") or ""), str(category.get("name") or ""))
            if canonical and canonical not in confirmed_reasons:
                confirmed_reasons.append(canonical)

        return confirmed_reasons, matched_imdb
