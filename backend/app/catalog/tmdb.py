"""Polite async TMDB API v3 client supporting both API keys and Read Access Tokens."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from ..providers.registry import provider_for_tmdb_id
from .rate_limiter import AsyncRateLimiter, is_background_task

logger = logging.getLogger(__name__)


class RateLimitError(RuntimeError):
    """Raised when TMDB asks the client to pause via HTTP 429."""

    def __init__(self, retry_after_sec: int = 30) -> None:
        super().__init__(f"TMDB rate limit requested retry after {retry_after_sec}s")
        self.retry_after_sec = retry_after_sec


# Standard TMDB genre ID -> name fallback map for discover payloads that return genre_ids
TMDB_GENRE_NAMES: dict[int, str] = {
    28: "Action",
    12: "Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    14: "Fantasy",
    36: "History",
    27: "Horror",
    10402: "Music",
    9648: "Mystery",
    10749: "Romance",
    878: "Sci-Fi",
    10770: "TV Movie",
    53: "Thriller",
    10752: "War",
    37: "Western",
    10759: "Action & Adventure",
    10762: "Kids",
    10763: "News",
    10764: "Reality",
    10765: "Sci-Fi & Fantasy",
    10766: "Soap",
    10767: "Talk",
    10768: "War & Politics",
}

MOVIE_RATING_ORDER: tuple[str, ...] = ("G", "PG", "PG-13", "R", "NC-17")
TV_RATING_ORDER: tuple[str, ...] = ("TV-Y", "TV-Y7", "TV-G", "TV-PG", "TV-14", "TV-MA")

CANONICAL_RATING_REASONS: tuple[str, ...] = (
    "Violence",
    "Language",
    "Sexual Content",
    "Nudity",
    "Substance Use",
    "Suggestive Dialogue",
    "Horror / Intense",
    "Gambling",
)

_DESCRIPTOR_ABBREV: dict[str, str] = {
    "V": "Violence",
    "FV": "Violence",
    "L": "Language",
    "S": "Sexual Content",
    "D": "Suggestive Dialogue",
}

_REASON_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Violence", ("violence", "violent", "gore", "blood", "murder", "shootout", "brutality", "martial arts", "combat", "war", "assault", "fight")),
    ("Language", ("language", "profanity", "swearing", "curse", "vulgar", "foul")),
    ("Sexual Content", ("sexual", "sex", "erotic", "sensual", "romance")),
    ("Nudity", ("nudity", "nude")),
    ("Substance Use", ("drug", "substance", "alcohol", "smoking", "marijuana", "cocaine", "addiction", "drinking")),
    ("Suggestive Dialogue", ("suggestive dialogue", "dialogue", "innuendo", "adult humor")),
    ("Horror / Intense", ("horror", "terror", "frightening", "scary", "slasher", "monster", "supernatural", "intense")),
    ("Gambling", ("gambling", "casino", "poker")),
)


def _normalize_reason_text(raw_term: str) -> str | None:
    clean = raw_term.strip()
    if not clean:
        return None
    abbr = _DESCRIPTOR_ABBREV.get(clean.upper())
    if abbr:
        return abbr
    low = clean.lower()
    for canonical, needles in _REASON_RULES:
        if any(needle in low for needle in needles):
            return canonical
    return None


class TMDBClient:
    """Async HTTP client for The Movie Database (TMDB) v3 REST API."""

    def __init__(self, base_url: str, limiter: AsyncRateLimiter | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter or AsyncRateLimiter("tmdb", max_rps=35.0, min_rps=4.0, concurrency=12)
        self._client = httpx.AsyncClient(
            timeout=15.0,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _auth(self, api_key: str) -> tuple[dict[str, str], dict[str, str]]:
        token = api_key.strip()
        if not token:
            raise ValueError("TMDB API key is not configured.")
        # TMDB v4 Read Access Tokens are JWTs (start with eyJ and contain dots)
        if token.startswith("eyJ") and "." in token:
            return {}, {"Authorization": f"Bearer {token}"}
        return {"api_key": token}, {}

    async def _get(self, api_key: str, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        auth_params, auth_headers = self._auth(api_key)
        merged_params = {**auth_params, **(params or {})}
        bg = is_background_task()
        if not bg and self.limiter.is_blocked:
            raise RateLimitError(retry_after_sec=max(1, int(self.limiter.seconds_until_unblocked())))
        try:
            async with self.limiter.acquire(max_wait_sec=None if bg else 4.0):
                resp = await self._client.get(f"{self.base_url}{path}", params=merged_params, headers=auth_headers)
        except TimeoutError:
            raise RateLimitError(retry_after_sec=max(1, int(self.limiter.seconds_until_unblocked() or 5)))
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", "10") or 10)
            self.limiter.record_rate_limit(retry_after)
            raise RateLimitError(retry_after_sec=retry_after)
        resp.raise_for_status()
        self.limiter.record_success()
        return resp.json()

    async def discover(
        self,
        api_key: str,
        *,
        media_type: str,
        region: str,
        tmdb_provider_ids: list[int],
        page: int = 1,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "language": "en-US",
            "watch_region": region,
            "sort_by": "popularity.desc",
            "page": page,
            "include_adult": "false",
        }
        if tmdb_provider_ids:
            params["with_watch_providers"] = "|".join(str(pid) for pid in tmdb_provider_ids)
        return await self._get(api_key, f"/discover/{media_type}", params)

    async def search(
        self,
        api_key: str,
        query: str,
        *,
        media_type: str | None = None,
        page: int = 1,
    ) -> dict[str, Any]:
        endpoint = {
            "movie": "/search/movie",
            "tv": "/search/tv",
        }.get(media_type or "", "/search/multi")
        return await self._get(
            api_key,
            endpoint,
            {"query": query, "language": "en-US", "page": page, "include_adult": "false"},
        )

    async def search_multi(self, api_key: str, query: str, page: int = 1) -> dict[str, Any]:
        return await self.search(api_key, query, media_type=None, page=page)

    async def get_details(self, api_key: str, media_type: str, tmdb_id: int, region: str) -> dict[str, Any]:
        extra = (
            "watch/providers,release_dates,keywords,external_ids"
            if media_type == "movie"
            else "watch/providers,content_ratings,keywords,external_ids"
        )
        data = await self._get(
            api_key,
            f"/{media_type}/{tmdb_id}",
            {"language": "en-US", "append_to_response": extra},
        )
        wp = data.get("watch/providers", {}).get("results", {}).get(region, {})
        return {"detail": data, "availability": self.extract_availability(wp)}

    async def get_external_imdb_id(self, api_key: str, media_type: str, tmdb_id: int) -> str:
        data = await self._get(api_key, f"/{media_type}/{tmdb_id}/external_ids")
        return str(data.get("imdb_id") or "").strip()

    async def get_watch_providers(self, api_key: str, media_type: str, tmdb_id: int, region: str) -> list[dict[str, Any]]:
        data = await self._get(api_key, f"/{media_type}/{tmdb_id}/watch/providers")
        wp = data.get("results", {}).get(region, {})
        return self.extract_availability(wp)

    async def get_season(self, api_key: str, tmdb_id: int, season_number: int) -> list[dict[str, Any]]:
        data = await self._get(api_key, f"/tv/{tmdb_id}/season/{season_number}", {"language": "en-US"})
        episodes: list[dict[str, Any]] = []
        for ep in data.get("episodes", []):
            episodes.append(
                {
                    "season_number": season_number,
                    "episode_number": ep.get("episode_number", 0),
                    "tmdb_episode_id": ep.get("id"),
                    "name": ep.get("name") or f"Episode {ep.get('episode_number', 0)}",
                    "overview": ep.get("overview") or "",
                    "still_path": ep.get("still_path"),
                    "runtime_minutes": ep.get("runtime"),
                    "air_date": ep.get("air_date"),
                }
            )
        return episodes

    @staticmethod
    def extract_availability(region_block: dict[str, Any]) -> list[dict[str, Any]]:
        tmdb_link = region_block.get("link")
        offers: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for offer_type in ("flatrate", "free", "ads", "buy", "rent"):
            for entry in region_block.get(offer_type, []):
                pid = provider_for_tmdb_id(int(entry.get("provider_id", -1)))
                if not pid:
                    continue
                key = (pid, offer_type)
                if key in seen:
                    continue
                seen.add(key)
                offers.append(
                    {
                        "provider_id": pid,
                        "offer_type": offer_type,
                        "tmdb_link": tmdb_link,
                    }
                )
        return offers

    @staticmethod
    def extract_content_advisories(
        raw: dict[str, Any], media_type: str, region: str = "US"
    ) -> tuple[str, list[str]]:
        """Extract regional MPAA/TV content rating and normalized rating reasons."""
        cert = ""
        reasons: list[str] = []

        def _add_reason(text: str, allow_raw_descriptor: bool = False) -> None:
            mapped = _normalize_reason_text(text)
            val = mapped or (text.strip().title() if allow_raw_descriptor and len(text.strip()) <= 32 else None)
            if val and val not in reasons:
                reasons.append(val)

        if media_type == "movie":
            entries = raw.get("release_dates", {}).get("results", [])
            region_entry = next((r for r in entries if r.get("iso_3166_1") == region), None)
            if region_entry is None and region != "US":
                region_entry = next((r for r in entries if r.get("iso_3166_1") == "US"), None)
            if region_entry:
                # Prefer theatrical/digital/physical releases with non-empty certification
                releases = sorted(
                    region_entry.get("release_dates", []),
                    key=lambda item: {3: 0, 4: 1, 5: 2, 1: 3, 2: 4}.get(int(item.get("type") or 99), 5),
                )
                for rel in releases:
                    c = (rel.get("certification") or "").strip().upper()
                    if c and not cert:
                        cert = c
                    for desc in rel.get("descriptors") or []:
                        _add_reason(str(desc), allow_raw_descriptor=True)
        else:
            entries = raw.get("content_ratings", {}).get("results", [])
            region_entry = next((r for r in entries if r.get("iso_3166_1") == region), None)
            if region_entry is None and region != "US":
                region_entry = next((r for r in entries if r.get("iso_3166_1") == "US"), None)
            if region_entry:
                cert = (region_entry.get("rating") or "").strip().upper()
                for desc in region_entry.get("descriptors") or []:
                    _add_reason(str(desc), allow_raw_descriptor=True)

        kw_block = raw.get("keywords", {})
        kw_list = kw_block.get("keywords") or kw_block.get("results") or []
        for kw in kw_list:
            name = kw.get("name") or ""
            _add_reason(str(name), allow_raw_descriptor=False)

        return cert, reasons

    @staticmethod
    def normalize_item(raw: dict[str, Any], media_type: str, region: str = "US") -> dict[str, Any]:
        tmdb_id = int(raw["id"])
        title = raw.get("title") or raw.get("name") or "Untitled"
        original_title = raw.get("original_title") or raw.get("original_name") or ""
        date_str = raw.get("release_date") or raw.get("first_air_date") or ""
        year = int(date_str[:4]) if len(date_str) >= 4 and date_str[:4].isdigit() else None

        genres: list[str] = []
        if raw.get("genres"):
            genres = [g["name"] for g in raw["genres"] if g.get("name")]
        elif raw.get("genre_ids"):
            genres = [TMDB_GENRE_NAMES[gid] for gid in raw["genre_ids"] if gid in TMDB_GENRE_NAMES]

        content_rating, rating_reasons = TMDBClient.extract_content_advisories(raw, media_type, region=region)
        ext_ids = raw.get("external_ids") or {}
        imdb_id = str(ext_ids.get("imdb_id") or raw.get("imdb_id") or "").strip()

        return {
            "id": f"tmdb:{media_type}:{tmdb_id}",
            "tmdb_id": tmdb_id,
            "media_type": media_type,
            "title": title,
            "original_title": original_title,
            "overview": raw.get("overview") or "",
            "release_year": year,
            "genres": genres,
            "rating": round(float(raw.get("vote_average") or 0.0), 1),
            "vote_count": int(raw.get("vote_count") or 0),
            "popularity": float(raw.get("popularity") or 0.0),
            "runtime_minutes": raw.get("runtime"),
            "number_of_seasons": raw.get("number_of_seasons"),
            "poster_path": raw.get("poster_path"),
            "backdrop_path": raw.get("backdrop_path"),
            "content_rating": content_rating,
            "rating_reasons": rating_reasons,
            "imdb_id": imdb_id,
        }
