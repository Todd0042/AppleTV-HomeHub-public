"""REST endpoints for Browse Movies, Browse TV Shows, Search, YouTube, Episodes, Artwork, and Sync."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..state import HomeHubContainer, get_hub

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


class MediaFlagsRequest(BaseModel):
    owned_apple_library: bool | None = None
    in_watchlist: bool | None = None


class SyncPauseRequest(BaseModel):
    paused: bool


class DateNightRequest(BaseModel):
    media_type: Literal["movie", "tv"] = "movie"
    user1_interests: str = Field(default="", max_length=250)
    user2_interests: str = Field(default="", max_length=250)
    provider_id: str | None = None
    enabled_only: bool = True
    genre: str | None = None
    content_rating: str | None = None
    rating_reason: str | None = None
    min_rating: float | None = None
    owned_only: bool = False
    watchlist_only: bool = False
    exclude_watched: bool = True
    exclude_ids: list[str] = Field(default_factory=list, max_length=100)


class RandomSortRequest(BaseModel):
    client_id: str = Field(..., min_length=1, max_length=120)


@router.post("/random-sort")
async def regenerate_random_sort_order(
    payload: RandomSortRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    """Generate and persist a full-DB random order uniquely for one client device."""
    count = await hub.repo.regenerate_random_sort_order(payload.client_id)
    return {"ok": True, "client_id": payload.client_id, "count": count}


@router.delete("/random-sort")
async def release_random_sort_order(
    client_id: str = Query(..., min_length=1, max_length=120),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    """Release a client device's saved random order immediately upon leaving Random sort."""
    released = await hub.repo.release_random_sort_order(client_id)
    return {"ok": True, "client_id": client_id, "released": released}


@router.get("/browse")
async def browse_catalog(
    media_type: str | None = Query(default=None),
    query: str = Query(default=""),
    provider_id: str | None = Query(default=None),
    enabled_only: bool = Query(default=True),
    genre: str | None = Query(default=None),
    content_rating: str | None = Query(default=None),
    rating_reason: str | None = Query(default=None),
    min_rating: float | None = Query(default=None),
    year_min: int | None = Query(default=None),
    year_max: int | None = Query(default=None),
    owned_only: bool = Query(default=False),
    watchlist_only: bool = Query(default=False),
    sort_by: str = Query(default="popularity"),
    client_id: str = Query(default="", max_length=120),
    limit: int = Query(default=50, ge=1, le=120),
    offset: int = Query(default=0, ge=0),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    region = await hub.sync_worker.get_watch_region()
    query_kwargs: dict[str, Any] = {
        "media_type": media_type,
        "query": query,
        "provider_id": provider_id or None,
        "enabled_providers_only": enabled_only and not owned_only and not provider_id,
        "genre": genre or None,
        "content_rating": content_rating or None,
        "rating_reason": rating_reason or None,
        "min_rating": min_rating,
        "year_min": year_min,
        "year_max": year_max,
        "owned_only": owned_only,
        "watchlist_only": watchlist_only,
        "sort_by": sort_by,
        "client_id": client_id,
        "region": region,
        "limit": limit,
        "offset": offset,
    }
    result = await hub.repo.query_media(**query_kwargs)

    clean_q = query.strip()
    remote_fetched = False
    if result["total"] == 0 and len(clean_q) >= 2:
        local_any = await hub.repo.query_media(
            media_type=media_type,
            query=clean_q,
            enabled_providers_only=False,
            region=region,
            limit=1,
        )
        if local_any["total"] == 0:
            tmdb_key = await hub.sync_worker.get_tmdb_key()
            if tmdb_key:
                try:
                    fetched = await hub.sync_worker.ingest_search_results(
                        tmdb_key,
                        clean_q,
                        region,
                        media_type=media_type,
                        deeplinks=hub.deeplinks,
                        full_hydrate_limit=3,
                    )
                    remote_fetched = bool(fetched)
                except Exception as exc:
                    logger.warning("Browse search auto-hydration failed for %r: %s", clean_q, exc)
                if remote_fetched:
                    result = await hub.repo.query_media(**query_kwargs)

    facets = await hub.repo.get_catalog_facets(
        media_type=media_type,
        enabled_providers_only=enabled_only and not owned_only,
        owned_only=owned_only,
        watchlist_only=watchlist_only,
        region=region,
    )
    stats = await hub.repo.get_catalog_stats()
    return {
        "total": result["total"],
        "items": result["items"],
        "genres": [g["value"] for g in facets["genres"]],
        "content_ratings": [c["value"] for c in facets["content_ratings"]],
        "rating_reasons": [r["value"] for r in facets["rating_reasons"]],
        "facets": facets,
        "stats": stats,
        "region": region,
        "remote_fetched": remote_fetched,
    }


@router.post("/date-night")
async def pick_date_night_match(
    payload: DateNightRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    region = await hub.sync_worker.get_watch_region()
    result = await hub.repo.pick_date_night_media(
        media_type=payload.media_type,
        user1_interests=payload.user1_interests,
        user2_interests=payload.user2_interests,
        provider_id=payload.provider_id or None,
        enabled_providers_only=payload.enabled_only and not payload.owned_only and not payload.provider_id,
        genre=payload.genre or None,
        content_rating=payload.content_rating or None,
        rating_reason=payload.rating_reason or None,
        min_rating=payload.min_rating,
        owned_only=payload.owned_only,
        watchlist_only=payload.watchlist_only,
        exclude_watched=payload.exclude_watched,
        exclude_ids=payload.exclude_ids,
        region=region,
    )
    if result["item"] is not None:
        result["item"] = await hub.sync_worker.hydrate_item_fully(
            result["item"],
            region=region,
            deeplinks=hub.deeplinks,
            include_tv_season=(payload.media_type == "tv"),
            include_dtdd=True,
        )
        await hub.repo.record_date_night_history(
            media_id=result["item"]["id"],
            media_type=payload.media_type,
            user1_interests=payload.user1_interests,
            user2_interests=payload.user2_interests,
            match_tier=result["match_tier"],
            matched_user1=result["matched_user1"],
            matched_user2=result["matched_user2"],
        )
    result["history"] = await hub.repo.list_date_night_history(
        media_type=payload.media_type,
        limit=25,
        region=region,
    )
    return result


@router.get("/date-night/history")
async def get_date_night_history(
    media_type: str | None = Query(default=None, pattern="^(movie|tv)$"),
    limit: int = Query(default=25, ge=1, le=100),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    region = await hub.sync_worker.get_watch_region()
    return {
        "items": await hub.repo.list_date_night_history(
            media_type=media_type,
            limit=limit,
            region=region,
        )
    }


@router.delete("/date-night/history")
async def clear_date_night_history(
    media_type: str | None = Query(default=None, pattern="^(movie|tv)$"),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    deleted = await hub.repo.delete_date_night_history(media_type=media_type)
    return {"deleted": deleted}


@router.delete("/date-night/history/{media_id}")
async def remove_date_night_history_item(
    media_id: str,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    deleted = await hub.repo.delete_date_night_history(media_id=media_id)
    return {"deleted": deleted}


@router.get("/search")
async def unified_search(
    query: str = Query(..., min_length=1, max_length=200),
    media_type: str | None = Query(default=None),
    include_youtube: bool = Query(default=True),
    include_tmdb: bool = Query(default=True),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    region = await hub.sync_worker.get_watch_region()
    local_res = await hub.repo.query_media(
        media_type=media_type,
        query=query,
        enabled_providers_only=False,
        region=region,
        limit=24,
    )
    tmdb_key = await hub.sync_worker.get_tmdb_key()
    tmdb_error = ""
    combined_by_id: dict[str, dict[str, Any]] = {item["id"]: item for item in local_res["items"]}

    if include_tmdb and tmdb_key:
        try:
            live_items = await hub.sync_worker.ingest_search_results(
                tmdb_key,
                query,
                region,
                media_type=media_type,
                deeplinks=hub.deeplinks,
                full_hydrate_limit=3,
            )
            for item in live_items:
                if media_type in {"movie", "tv"} and item["media_type"] != media_type:
                    continue
                combined_by_id[item["id"]] = item
        except Exception as exc:
            tmdb_error = str(exc)
            logger.warning("TMDB live search failed: %s", exc)

    youtube_videos: list[dict[str, Any]] = []
    youtube_error = ""
    if include_youtube:
        try:
            youtube_videos = await hub.youtube.search(query, limit=12)
        except Exception as exc:
            youtube_error = str(exc)
            logger.warning("YouTube search failed: %s", exc)

    ordered_media = sorted(
        combined_by_id.values(),
        key=lambda item: float(item.get("popularity") or 0.0),
        reverse=True,
    )
    return {
        "query": query,
        "tmdb_configured": bool(tmdb_key),
        "tmdb_error": tmdb_error,
        "media": ordered_media,
        "youtube": youtube_videos,
        "youtube_error": youtube_error,
    }


@router.get("/youtube")
async def youtube_search(
    query: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(default=18, ge=1, le=30),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    try:
        items = await hub.youtube.search(query, limit=limit)
        return {"query": query, "items": items}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"YouTube search failed: {exc}") from exc


@router.get("/media/{media_id}")
async def get_media_detail(media_id: str, hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    region = await hub.sync_worker.get_watch_region()
    item = await hub.repo.get_media_detail(media_id, region=region)
    if not item:
        raise HTTPException(status_code=404, detail="Media item not found.")

    item = await hub.sync_worker.hydrate_item_fully(
        item,
        region=region,
        deeplinks=hub.deeplinks,
        include_tv_season=False,
        include_dtdd=True,
    )
    return {"item": item}


@router.get("/media/{media_id}/season/{season_number}")
async def get_tv_season(
    media_id: str,
    season_number: int,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    item = await hub.repo.get_media_detail(media_id)
    if not item or item["media_type"] != "tv":
        raise HTTPException(status_code=404, detail="TV show not found.")

    episodes = await hub.repo.get_episodes(media_id, season_number)
    tmdb_key = await hub.sync_worker.get_tmdb_key()
    if not episodes and tmdb_key:
        try:
            episodes = await hub.tmdb.get_season(tmdb_key, item["tmdb_id"], season_number)
            await hub.repo.upsert_episodes(media_id, episodes)
            episodes = await hub.repo.get_episodes(media_id, season_number)
        except Exception as exc:
            logger.warning("Failed fetching season %s for %s: %s", season_number, media_id, exc)

    return {"media_id": media_id, "season_number": season_number, "episodes": episodes}


@router.patch("/media/{media_id}/flags")
async def update_media_flags(
    media_id: str,
    payload: MediaFlagsRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    region = await hub.sync_worker.get_watch_region()
    if payload.owned_apple_library is not None:
        ok = await hub.repo.set_owned_apple_library(media_id, payload.owned_apple_library)
        if not ok:
            raise HTTPException(status_code=404, detail="Media item not found.")
    if payload.in_watchlist is not None:
        ok = await hub.repo.set_watchlist(media_id, payload.in_watchlist)
        if not ok:
            raise HTTPException(status_code=404, detail="Media item not found.")
    item = await hub.repo.get_media_detail(media_id, region=region)
    return {"item": item}


@router.get("/history")
async def get_play_history(
    limit: int = Query(default=25, ge=1, le=100),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    return {"items": await hub.repo.list_play_history(limit=limit)}


@router.get("/artwork/{size}/{image_path:path}")
async def get_artwork(size: str, image_path: str, hub: HomeHubContainer = Depends(get_hub)):
    cached = await hub.artwork.get_or_fetch(size, image_path)
    if not cached:
        raise HTTPException(status_code=404, detail="Artwork not found.")
    return FileResponse(cached)


@router.get("/sync/status")
async def get_sync_status(hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    return await hub.sync_worker.get_status()


@router.post("/sync/run")
async def trigger_sync_batch(
    pages: int = Query(default=1, ge=1, le=25),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    return await hub.sync_worker.sync_batch(pages=pages)


@router.post("/sync/pause")
async def toggle_sync_pause(
    payload: SyncPauseRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    await hub.repo.set_setting("sync_paused", "1" if payload.paused else "0")
    return await hub.sync_worker.refresh_state_flags()


@router.post("/sync/watch-links")
async def cache_watch_links_batch(
    limit: int = Query(default=100, ge=1, le=500),
    background: bool = Query(default=False),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    """Fetch and store Watchmode provider deep links in SQLite for top unchecked catalog titles."""
    return await hub.sync_worker.enrich_watchmode_batch(limit=limit, is_background=background)


@router.post("/sync/advisories")
async def enrich_advisories_batch(
    limit: int = Query(default=100, ge=1, le=500),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    """Fetch and merge DoesTheDogDie content advisories for unchecked catalog titles."""
    return await hub.sync_worker.enrich_dtdd_batch(limit=limit)


@router.post("/sync/itunes")
async def cache_itunes_links_batch(
    limit: int = Query(default=40, ge=1, le=100),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    """Pre-cache Apple TV Hub deep links via iTunes Search paced to Apple's ~20 calls/min ceiling."""
    return await hub.sync_worker.enrich_itunes_batch(limit=limit)
