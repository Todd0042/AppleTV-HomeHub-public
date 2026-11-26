"""Async SQLite repository with FTS5 search for AppleTV-HomeHub."""

from __future__ import annotations

import asyncio
import json
import random
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from ..catalog.date_night import select_date_night_candidate
from ..providers.registry import PROVIDERS, PROVIDER_BY_ID, match_installed_app_to_provider

_SCHEMA_PATH = Path(__file__).with_name("schema.sql")

CATALOG_SORT_MODES: dict[str, str] = {
    "popularity": "m.popularity DESC, m.rating DESC, m.id ASC",
    "rating": "m.rating DESC, m.vote_count DESC, m.popularity DESC, m.id ASC",
    "most_voted": "m.vote_count DESC, m.rating DESC, m.id ASC",
    "newest": "COALESCE(m.release_year, 0) DESC, m.popularity DESC, m.id ASC",
    "oldest": "CASE WHEN m.release_year IS NULL OR m.release_year = 0 THEN 9999 ELSE m.release_year END ASC, m.popularity DESC, m.id ASC",
    "title": "m.title COLLATE NOCASE ASC, m.id ASC",
    "title_desc": "m.title COLLATE NOCASE DESC, m.id ASC",
}


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _sanitize_fts_query(raw: str) -> str:
    """Convert user search string into safe FTS5 prefix terms."""
    tokens = re.findall(r"[A-Za-z0-9]+", raw.strip())
    if not tokens:
        return ""
    return " ".join(f'"{tok}"*' for tok in tokens[:8])


_MOVIE_RATING_ORDER: tuple[str, ...] = ("G", "PG", "PG-13", "R", "NC-17")
_TV_RATING_ORDER: tuple[str, ...] = ("TV-Y", "TV-Y7", "TV-G", "TV-PG", "TV-14", "TV-MA")


def _expand_rating_filter(expr: str, media_type: str | None) -> tuple[str, list[str]]:
    """Expand 'min:PG', 'max:PG-13', 'above:R', or exact 'R' into a SQL filter operator and values."""
    clean = expr.strip().upper()
    if not clean:
        return ("IN", [])

    if clean.startswith("ABOVE:"):
        bound = clean.split(":", 1)[1]
        scale = _TV_RATING_ORDER if bound.startswith("TV-") or media_type == "tv" else _MOVIE_RATING_ORDER
        if bound in scale:
            idx = scale.index(bound)
            # Exclude all certifications at or below bound so anything strictly higher matches
            return ("NOT_IN", list(scale[: idx + 1]))
        return ("NOT_IN", [bound])

    if clean.startswith("MIN:") or clean.startswith("MAX:"):
        mode, bound = clean.split(":", 1)
        scale = _TV_RATING_ORDER if bound.startswith("TV-") or media_type == "tv" else _MOVIE_RATING_ORDER
        if bound not in scale:
            return ("IN", [bound])
        idx = scale.index(bound)
        if mode == "MIN":
            return ("NOT_IN", list(scale[:idx])) if idx > 0 else ("NOT_IN", [])
        return ("IN", list(scale[: idx + 1]))

    return ("IN", [clean])


class DatabaseRepository:
    """Async SQLite persistence layer for devices, apps, providers, catalog, and settings."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()

    async def init(self) -> None:
        """Open SQLite connection, apply schema, and migrate legacy columns if needed."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(str(self.db_path), timeout=30.0)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA busy_timeout = 10000")
        schema_sql = _SCHEMA_PATH.read_text(encoding="utf-8")
        await self._conn.executescript(schema_sql)

        cur = await self._conn.execute("PRAGMA table_info(media_items)")
        cols = {row["name"] for row in await cur.fetchall()}
        if "content_rating" not in cols:
            await self._conn.execute("ALTER TABLE media_items ADD COLUMN content_rating TEXT NOT NULL DEFAULT ''")
        if "rating_reasons_json" not in cols:
            await self._conn.execute("ALTER TABLE media_items ADD COLUMN rating_reasons_json TEXT NOT NULL DEFAULT '[]'")
        if "imdb_id" not in cols:
            await self._conn.execute("ALTER TABLE media_items ADD COLUMN imdb_id TEXT NOT NULL DEFAULT ''")
        if "dtdd_checked_at" not in cols:
            await self._conn.execute("ALTER TABLE media_items ADD COLUMN dtdd_checked_at TEXT NOT NULL DEFAULT ''")
        if "watchmode_checked_at" not in cols:
            await self._conn.execute("ALTER TABLE media_items ADD COLUMN watchmode_checked_at TEXT NOT NULL DEFAULT ''")
        if "itunes_checked_at" not in cols:
            await self._conn.execute("ALTER TABLE media_items ADD COLUMN itunes_checked_at TEXT NOT NULL DEFAULT ''")
        await self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_media_content_rating ON media_items(content_rating)"
        )
        await self._conn.commit()

    async def close(self) -> None:
        """Close the SQLite connection."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("DatabaseRepository is not initialized")
        return self._conn

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------
    async def get_setting(self, key: str, default: str = "") -> str:
        cur = await self.conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        now = utc_now_iso()
        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO app_settings(key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )
            await self.conn.commit()

    async def get_all_settings(self) -> dict[str, str]:
        cur = await self.conn.execute("SELECT key, value FROM app_settings")
        rows = await cur.fetchall()
        return {row["key"]: row["value"] for row in rows}

    # ------------------------------------------------------------------
    # Devices & Installed Apps
    # ------------------------------------------------------------------
    async def upsert_device(self, device: dict[str, Any]) -> None:
        now = utc_now_iso()
        existing = await self.get_device(device["id"])
        is_active = device.get("is_active")
        if is_active is None:
            if existing is not None:
                is_active = existing["is_active"]
            else:
                cur = await self.conn.execute("SELECT COUNT(*) AS c FROM devices WHERE is_active = 1")
                row = await cur.fetchone()
                is_active = 1 if (row and row["c"] == 0) else 0

        await self.conn.execute(
            """
            INSERT INTO devices(
                id, name, address, model, raw_model, os_name, os_version,
                capabilities_json, paired, paired_protocols_json, is_active,
                created_at, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = COALESCE(NULLIF(excluded.name, ''), devices.name),
                address = excluded.address,
                model = excluded.model,
                raw_model = excluded.raw_model,
                os_name = excluded.os_name,
                os_version = excluded.os_version,
                capabilities_json = excluded.capabilities_json,
                paired = MAX(devices.paired, excluded.paired),
                paired_protocols_json = excluded.paired_protocols_json,
                last_seen_at = excluded.last_seen_at
            """,
            (
                device["id"],
                device["name"],
                device["address"],
                device.get("model", "Apple TV"),
                device.get("raw_model", ""),
                device.get("os_name", "TvOS"),
                device.get("os_version", ""),
                json.dumps(device.get("capabilities", [])),
                1 if device.get("paired") else 0,
                json.dumps(device.get("paired_protocols", [])),
                1 if is_active else 0,
                now,
                now,
            ),
        )
        await self.conn.commit()

    def _row_to_device(self, row: aiosqlite.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "address": row["address"],
            "model": row["model"],
            "raw_model": row["raw_model"],
            "os_name": row["os_name"],
            "os_version": row["os_version"],
            "capabilities": json.loads(row["capabilities_json"]),
            "paired": bool(row["paired"]),
            "paired_protocols": json.loads(row["paired_protocols_json"]),
            "is_active": bool(row["is_active"]),
            "created_at": row["created_at"],
            "last_seen_at": row["last_seen_at"],
        }

    async def list_devices(self) -> list[dict[str, Any]]:
        cur = await self.conn.execute("SELECT * FROM devices ORDER BY is_active DESC, name COLLATE NOCASE ASC")
        return [self._row_to_device(r) for r in await cur.fetchall()]

    async def get_device(self, device_id: str) -> dict[str, Any] | None:
        cur = await self.conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,))
        row = await cur.fetchone()
        return self._row_to_device(row) if row else None

    async def set_active_device(self, device_id: str) -> bool:
        dev = await self.get_device(device_id)
        if not dev:
            return False
        await self.conn.execute("UPDATE devices SET is_active = CASE WHEN id = ? THEN 1 ELSE 0 END", (device_id,))
        await self.conn.commit()
        return True

    async def rename_device(self, device_id: str, new_name: str) -> bool:
        cur = await self.conn.execute("UPDATE devices SET name = ? WHERE id = ?", (new_name.strip(), device_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def mark_device_paired(self, device_id: str, protocols: list[str]) -> None:
        await self.conn.execute(
            "UPDATE devices SET paired = 1, paired_protocols_json = ?, last_seen_at = ? WHERE id = ?",
            (json.dumps(protocols), utc_now_iso(), device_id),
        )
        await self.conn.commit()

    async def delete_device(self, device_id: str) -> bool:
        cur = await self.conn.execute("DELETE FROM devices WHERE id = ?", (device_id,))
        await self.conn.commit()
        return cur.rowcount > 0

    async def replace_device_apps(self, device_id: str, apps: list[dict[str, str]]) -> list[str]:
        """Replace cached installed apps for a device and refresh auto household providers."""
        now = utc_now_iso()
        await self.conn.execute("DELETE FROM device_apps WHERE device_id = ?", (device_id,))
        discovered_providers: set[str] = set()
        for app in apps:
            bundle_id = app["bundle_id"]
            app_name = app["name"]
            provider_id = match_installed_app_to_provider(bundle_id, app_name)
            if provider_id:
                discovered_providers.add(provider_id)
            await self.conn.execute(
                """
                INSERT INTO device_apps(device_id, bundle_id, app_name, provider_id, last_scanned_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (device_id, bundle_id, app_name, provider_id, now),
            )
        await self.conn.commit()
        await self.sync_household_providers_from_apps()
        return sorted(discovered_providers)

    async def get_device_apps(self, device_id: str) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            "SELECT bundle_id, app_name, provider_id, last_scanned_at FROM device_apps WHERE device_id = ? ORDER BY app_name COLLATE NOCASE ASC",
            (device_id,),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def get_installed_bundle_for_provider(self, device_id: str, provider_id: str) -> dict[str, Any] | None:
        cur = await self.conn.execute(
            """
            SELECT bundle_id, app_name, provider_id
            FROM device_apps
            WHERE device_id = ? AND provider_id = ?
            ORDER BY CASE WHEN bundle_id = 'com.apple.TVWatchList' THEN 0 ELSE 1 END, bundle_id ASC
            LIMIT 1
            """,
            (device_id, provider_id),
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def sync_household_providers_from_apps(self) -> None:
        """Ensure union of providers detected across paired Apple TVs is enabled in household_providers."""
        now = utc_now_iso()
        cur = await self.conn.execute(
            "SELECT DISTINCT provider_id FROM device_apps WHERE provider_id IS NOT NULL"
        )
        found = {r["provider_id"] for r in await cur.fetchall() if r["provider_id"] in PROVIDER_BY_ID}
        for pid in found:
            await self.conn.execute(
                """
                INSERT INTO household_providers(provider_id, enabled, source, updated_at)
                VALUES (?, 1, 'auto', ?)
                ON CONFLICT(provider_id) DO NOTHING
                """,
                (pid, now),
            )
        await self.conn.commit()

    async def set_household_provider(self, provider_id: str, enabled: bool, source: str = "manual") -> None:
        if provider_id not in PROVIDER_BY_ID:
            raise ValueError(f"Unsupported provider: {provider_id}")
        await self.conn.execute(
            """
            INSERT INTO household_providers(provider_id, enabled, source, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(provider_id) DO UPDATE SET
                enabled = excluded.enabled,
                source = excluded.source,
                updated_at = excluded.updated_at
            """,
            (provider_id, 1 if enabled else 0, source, utc_now_iso()),
        )
        await self.conn.commit()

    async def get_household_providers_matrix(self) -> dict[str, Any]:
        """Return all 11 supported providers with household status and per-device installation flags."""
        cur_hp = await self.conn.execute("SELECT provider_id, enabled, source, updated_at FROM household_providers")
        hp_map = {r["provider_id"]: dict(r) for r in await cur_hp.fetchall()}

        devices = await self.list_devices()
        cur_apps = await self.conn.execute(
            "SELECT device_id, provider_id, bundle_id, app_name FROM device_apps WHERE provider_id IS NOT NULL"
        )
        installed_lookup: dict[tuple[str, str], dict[str, str]] = {}
        for r in await cur_apps.fetchall():
            installed_lookup[(r["device_id"], r["provider_id"])] = {
                "bundle_id": r["bundle_id"],
                "app_name": r["app_name"],
            }

        providers_out = []
        for prov in PROVIDERS:
            hp = hp_map.get(prov.id)
            installed_on = []
            missing_on = []
            for dev in devices:
                if (dev["id"], prov.id) in installed_lookup:
                    installed_on.append({"id": dev["id"], "name": dev["name"]})
                elif "app_list" in dev["capabilities"]:
                    missing_on.append({"id": dev["id"], "name": dev["name"]})

            providers_out.append(
                {
                    "id": prov.id,
                    "name": prov.name,
                    "short_label": prov.short_label,
                    "accent_color": prov.accent_color,
                    "app_store_id": prov.app_store_id,
                    "supports_free": prov.supports_free,
                    "supports_purchased": prov.supports_purchased,
                    "prefer_apple_tv_hub": prov.prefer_apple_tv_hub,
                    "app_launch_only_on_web_url": prov.app_launch_only_on_web_url,
                    "enabled": bool(hp["enabled"]) if hp else False,
                    "source": hp["source"] if hp else "unconfigured",
                    "installed_on": installed_on,
                    "missing_on": missing_on,
                }
            )
        return {"providers": providers_out, "devices": devices}

    async def get_enabled_provider_ids(self) -> list[str]:
        cur = await self.conn.execute("SELECT provider_id FROM household_providers WHERE enabled = 1")
        return [r["provider_id"] for r in await cur.fetchall() if r["provider_id"] in PROVIDER_BY_ID]

    # ------------------------------------------------------------------
    # Media Catalog, FTS5 & Availability
    # ------------------------------------------------------------------
    async def upsert_media_item(
        self,
        item: dict[str, Any],
        availability: list[dict[str, Any]] | None = None,
        region: str = "US",
    ) -> None:
        """Insert or update a media item, refresh its FTS5 record, and optionally merge provider offers."""
        now = utc_now_iso()
        genres = item.get("genres") or []
        genres_json = json.dumps(genres)
        content_rating = (item.get("content_rating") or "").strip().upper()
        rating_reasons = item.get("rating_reasons") or []
        rating_reasons_json = json.dumps(rating_reasons)
        imdb_id = (item.get("imdb_id") or "").strip()

        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO media_items(
                    id, tmdb_id, media_type, title, original_title, overview,
                    release_year, genres_json, rating, vote_count, popularity,
                    runtime_minutes, number_of_seasons, poster_path, backdrop_path,
                    content_rating, rating_reasons_json, imdb_id,
                    owned_apple_library, in_watchlist, last_synced_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    original_title = COALESCE(NULLIF(excluded.original_title, ''), media_items.original_title),
                    overview = COALESCE(NULLIF(excluded.overview, ''), media_items.overview),
                    release_year = COALESCE(excluded.release_year, media_items.release_year),
                    genres_json = CASE WHEN excluded.genres_json != '[]' THEN excluded.genres_json ELSE media_items.genres_json END,
                    rating = excluded.rating,
                    vote_count = excluded.vote_count,
                    popularity = excluded.popularity,
                    runtime_minutes = COALESCE(excluded.runtime_minutes, media_items.runtime_minutes),
                    number_of_seasons = COALESCE(excluded.number_of_seasons, media_items.number_of_seasons),
                    poster_path = COALESCE(excluded.poster_path, media_items.poster_path),
                    backdrop_path = COALESCE(excluded.backdrop_path, media_items.backdrop_path),
                    content_rating = COALESCE(NULLIF(excluded.content_rating, ''), media_items.content_rating),
                    rating_reasons_json = CASE
                        WHEN media_items.dtdd_checked_at != '' THEN media_items.rating_reasons_json
                        WHEN excluded.rating_reasons_json != '[]' THEN excluded.rating_reasons_json
                        ELSE media_items.rating_reasons_json
                    END,
                    imdb_id = COALESCE(NULLIF(excluded.imdb_id, ''), media_items.imdb_id),
                    last_synced_at = excluded.last_synced_at
                """,
                (
                    item["id"],
                    item["tmdb_id"],
                    item["media_type"],
                    item["title"],
                    item.get("original_title", ""),
                    item.get("overview", ""),
                    item.get("release_year"),
                    genres_json,
                    float(item.get("rating", 0.0) or 0.0),
                    int(item.get("vote_count", 0) or 0),
                    float(item.get("popularity", 0.0) or 0.0),
                    item.get("runtime_minutes"),
                    item.get("number_of_seasons"),
                    item.get("poster_path"),
                    item.get("backdrop_path"),
                    content_rating,
                    rating_reasons_json,
                    imdb_id,
                    now,
                    now,
                ),
            )

            # Keep FTS5 synchronized
            await self.conn.execute("DELETE FROM media_fts WHERE media_id = ?", (item["id"],))
            await self.conn.execute(
                "INSERT INTO media_fts(media_id, title, overview, genres) VALUES (?, ?, ?, ?)",
                (item["id"], item["title"], item.get("overview", ""), " ".join(genres)),
            )

            if availability is not None:
                for offer in availability:
                    await self.conn.execute(
                        """
                        INSERT INTO media_availability(media_id, provider_id, region, offer_type, tmdb_link, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(media_id, provider_id, region, offer_type) DO UPDATE SET
                            tmdb_link = COALESCE(excluded.tmdb_link, media_availability.tmdb_link),
                            updated_at = excluded.updated_at
                        """,
                        (
                            item["id"],
                            offer["provider_id"],
                            region,
                            offer.get("offer_type", "flatrate"),
                            offer.get("tmdb_link"),
                            now,
                        ),
                    )

            await self.conn.commit()

    async def replace_media_availability(
        self, media_id: str, availability: list[dict[str, Any]], region: str = "US"
    ) -> None:
        now = utc_now_iso()
        await self.conn.execute(
            "DELETE FROM media_availability WHERE media_id = ? AND region = ?",
            (media_id, region),
        )
        for offer in availability:
            await self.conn.execute(
                """
                INSERT INTO media_availability(media_id, provider_id, region, offer_type, tmdb_link, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(media_id, provider_id, region, offer_type) DO UPDATE SET
                    tmdb_link = COALESCE(excluded.tmdb_link, media_availability.tmdb_link),
                    updated_at = excluded.updated_at
                """,
                (
                    media_id,
                    offer["provider_id"],
                    region,
                    offer.get("offer_type", "flatrate"),
                    offer.get("tmdb_link"),
                    now,
                ),
            )
        await self.conn.commit()

    async def _attach_providers(self, items: list[dict[str, Any]], region: str) -> list[dict[str, Any]]:
        if not items:
            return []
        ids = [it["id"] for it in items]
        placeholders = ",".join("?" for _ in ids)
        cur = await self.conn.execute(
            f"""
            SELECT media_id, provider_id, offer_type, tmdb_link
            FROM media_availability
            WHERE region = ? AND media_id IN ({placeholders})
            """,
            (region, *ids),
        )
        by_media: dict[str, list[dict[str, Any]]] = {mid: [] for mid in ids}
        for r in await cur.fetchall():
            prov = PROVIDER_BY_ID.get(r["provider_id"])
            if not prov:
                continue
            by_media[r["media_id"]].append(
                {
                    "provider_id": r["provider_id"],
                    "name": prov.name,
                    "short_label": prov.short_label,
                    "accent_color": prov.accent_color,
                    "offer_type": r["offer_type"],
                    "tmdb_link": r["tmdb_link"],
                }
            )
        cur_links = await self.conn.execute(
            f"""
            SELECT media_id, provider_id, url, resolution_tier
            FROM deep_link_cache
            WHERE season_number = 0 AND episode_number = 0 AND media_id IN ({placeholders})
            """,
            ids,
        )
        links_by_media: dict[str, dict[str, dict[str, str]]] = {mid: {} for mid in ids}
        for r in await cur_links.fetchall():
            links_by_media[r["media_id"]][r["provider_id"]] = {
                "url": r["url"],
                "resolution_tier": r["resolution_tier"],
            }

        for it in items:
            offers = by_media.get(it["id"], [])
            cached_links = links_by_media.get(it["id"], {})
            if it["owned_apple_library"] and not any(o["provider_id"] == "apple_tv" for o in offers):
                apple = PROVIDER_BY_ID["apple_tv"]
                offers.insert(
                    0,
                    {
                        "provider_id": "apple_tv",
                        "name": "Apple TV (Owned)",
                        "short_label": apple.short_label,
                        "accent_color": apple.accent_color,
                        "offer_type": "owned",
                        "tmdb_link": None,
                    },
                )
            apple_link = cached_links.get("apple_tv")
            apple_hub_url = (
                apple_link["url"]
                if (apple_link and apple_link["url"].rstrip("/") != "https://tv.apple.com")
                else None
            )
            for offer in offers:
                pid = offer["provider_id"]
                prov = PROVIDER_BY_ID.get(pid)
                dl = cached_links.get(pid)
                direct_dl = (
                    dl if (dl and dl["resolution_tier"] in {"watchmode_direct", "manual_verified"}) else None
                )
                if prov and prov.prefer_apple_tv_hub and not direct_dl:
                    if apple_hub_url:
                        offer["deep_link_url"] = apple_hub_url
                        offer["deep_link_tier"] = "apple_tv_hub"
                        offer["via_apple_tv_hub"] = True
                    else:
                        offer["deep_link_url"] = None
                        offer["deep_link_tier"] = None
                        offer["via_apple_tv_hub"] = False
                elif (
                    prov
                    and prov.app_launch_only_on_web_url
                    and dl
                    and dl["resolution_tier"] == "watchmode_web_url"
                ):
                    offer["deep_link_url"] = None
                    offer["deep_link_tier"] = None
                    offer["via_apple_tv_hub"] = False
                else:
                    offer["deep_link_url"] = dl["url"] if dl else None
                    offer["deep_link_tier"] = dl["resolution_tier"] if dl else None
                    offer["via_apple_tv_hub"] = False
            it["providers"] = offers
            it["deep_links"] = cached_links
        return items

    def _row_to_media(self, row: aiosqlite.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "tmdb_id": row["tmdb_id"],
            "media_type": row["media_type"],
            "title": row["title"],
            "original_title": row["original_title"],
            "overview": row["overview"],
            "release_year": row["release_year"],
            "genres": json.loads(row["genres_json"]),
            "rating": row["rating"],
            "vote_count": row["vote_count"],
            "popularity": row["popularity"],
            "runtime_minutes": row["runtime_minutes"],
            "number_of_seasons": row["number_of_seasons"],
            "poster_path": row["poster_path"],
            "backdrop_path": row["backdrop_path"],
            "content_rating": row["content_rating"],
            "rating_reasons": json.loads(row["rating_reasons_json"] or "[]"),
            "imdb_id": row["imdb_id"] if "imdb_id" in row.keys() else "",
            "dtdd_checked_at": row["dtdd_checked_at"] if "dtdd_checked_at" in row.keys() else "",
            "watchmode_checked_at": row["watchmode_checked_at"],
            "owned_apple_library": bool(row["owned_apple_library"]),
            "in_watchlist": bool(row["in_watchlist"]),
            "last_synced_at": row["last_synced_at"],
        }

    async def _build_catalog_scope(
        self,
        *,
        media_type: str | None = None,
        provider_id: str | None = None,
        enabled_providers_only: bool = False,
        owned_only: bool = False,
        watchlist_only: bool = False,
        region: str = "US",
    ) -> tuple[list[str], list[Any], list[str]]:
        """Build shared SQL scope clauses and enabled provider IDs for browse queries and facets."""
        where = ["1=1"]
        params: list[Any] = []
        enabled_ids: list[str] = []

        if media_type in {"movie", "tv"}:
            where.append("m.media_type = ?")
            params.append(media_type)

        if provider_id:
            if provider_id == "apple_tv":
                where.append(
                    "(m.owned_apple_library = 1 OR EXISTS (SELECT 1 FROM media_availability ma WHERE ma.media_id = m.id AND ma.provider_id = 'apple_tv' AND ma.region = ?))"
                )
                params.append(region)
            else:
                where.append(
                    "EXISTS (SELECT 1 FROM media_availability ma WHERE ma.media_id = m.id AND ma.provider_id = ? AND ma.region = ?)"
                )
                params.extend([provider_id, region])
        elif enabled_providers_only:
            enabled_ids = await self.get_enabled_provider_ids()
            if enabled_ids:
                placeholders = ",".join("?" for _ in enabled_ids)
                where.append(
                    f"(m.owned_apple_library = 1 OR EXISTS (SELECT 1 FROM media_availability ma WHERE ma.media_id = m.id AND ma.region = ? AND ma.provider_id IN ({placeholders})))"
                )
                params.extend([region, *enabled_ids])

        if owned_only:
            where.append("m.owned_apple_library = 1")

        if watchlist_only:
            where.append("m.in_watchlist = 1")

        return where, params, enabled_ids

    async def _build_media_filters(
        self,
        *,
        media_type: str | None = None,
        query: str = "",
        provider_id: str | None = None,
        enabled_providers_only: bool = False,
        genre: str | None = None,
        content_rating: str | None = None,
        rating_reason: str | None = None,
        min_rating: float | None = None,
        year_min: int | None = None,
        year_max: int | None = None,
        owned_only: bool = False,
        watchlist_only: bool = False,
        exclude_watched: bool = False,
        region: str = "US",
    ) -> tuple[list[str], list[str], list[Any]]:
        """Assemble shared SQL joins, where clauses, and params for browse queries and Date Night picks."""
        where, params, _ = await self._build_catalog_scope(
            media_type=media_type,
            provider_id=provider_id,
            enabled_providers_only=enabled_providers_only,
            owned_only=owned_only,
            watchlist_only=watchlist_only,
            region=region,
        )
        joins: list[str] = []

        fts_expr = _sanitize_fts_query(query)
        if fts_expr:
            joins.append("JOIN media_fts f ON f.media_id = m.id")
            where.append("media_fts MATCH ?")
            params.append(fts_expr)

        if genre:
            where.append("EXISTS (SELECT 1 FROM json_each(m.genres_json) je WHERE LOWER(je.value) = LOWER(?))")
            params.append(genre)

        if content_rating:
            op, certs = _expand_rating_filter(content_rating, media_type)
            if op == "NOT_IN":
                where.append("UPPER(m.content_rating) != ''")
                if certs:
                    placeholders = ",".join("?" for _ in certs)
                    where.append(f"UPPER(m.content_rating) NOT IN ({placeholders})")
                    params.extend(certs)
            elif certs:
                placeholders = ",".join("?" for _ in certs)
                where.append(f"UPPER(m.content_rating) IN ({placeholders})")
                params.extend(certs)

        if rating_reason:
            raw_reason = rating_reason.strip()
            if raw_reason.lower().startswith("exclude:"):
                target_reason = raw_reason.split(":", 1)[1].strip()
                if target_reason:
                    where.append(
                        "NOT EXISTS (SELECT 1 FROM json_each(m.rating_reasons_json) jr WHERE LOWER(jr.value) = LOWER(?))"
                    )
                    params.append(target_reason)
            else:
                target_reason = (
                    raw_reason.split(":", 1)[1].strip()
                    if raw_reason.lower().startswith("include:")
                    else raw_reason
                )
                if target_reason:
                    where.append(
                        "EXISTS (SELECT 1 FROM json_each(m.rating_reasons_json) jr WHERE LOWER(jr.value) = LOWER(?))"
                    )
                    params.append(target_reason)

        if min_rating is not None and min_rating > 0:
            where.append("m.rating >= ?")
            params.append(min_rating)

        if year_min is not None:
            where.append("m.release_year >= ?")
            params.append(year_min)

        if year_max is not None:
            where.append("m.release_year <= ?")
            params.append(year_max)

        if exclude_watched:
            where.append("NOT EXISTS (SELECT 1 FROM play_history ph WHERE ph.media_id = m.id)")

        return joins, where, params

    async def query_media(
        self,
        *,
        media_type: str | None = None,
        query: str = "",
        provider_id: str | None = None,
        enabled_providers_only: bool = False,
        genre: str | None = None,
        content_rating: str | None = None,
        rating_reason: str | None = None,
        min_rating: float | None = None,
        year_min: int | None = None,
        year_max: int | None = None,
        owned_only: bool = False,
        watchlist_only: bool = False,
        sort_by: str = "popularity",
        client_id: str = "",
        region: str = "US",
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        joins, where, params = await self._build_media_filters(
            media_type=media_type,
            query=query,
            provider_id=provider_id,
            enabled_providers_only=enabled_providers_only,
            genre=genre,
            content_rating=content_rating,
            rating_reason=rating_reason,
            min_rating=min_rating,
            year_min=year_min,
            year_max=year_max,
            owned_only=owned_only,
            watchlist_only=watchlist_only,
            region=region,
        )

        join_sql = " ".join(joins)
        where_sql = " AND ".join(where)

        count_cur = await self.conn.execute(f"SELECT COUNT(*) AS c FROM media_items m {join_sql} WHERE {where_sql}", params)
        total_row = await count_cur.fetchone()
        total = total_row["c"] if total_row else 0

        if sort_by == "random":
            effective_client = client_id.strip() or "default"
            if not await self.has_random_sort_order(effective_client):
                await self.regenerate_random_sort_order(effective_client)
            data_joins = ["LEFT JOIN random_sort_orders rs ON rs.media_id = m.id AND rs.client_id = ?", *joins]
            data_params: tuple[Any, ...] = (effective_client, *params, limit, offset)
            order_sql = "CASE WHEN rs.position IS NULL THEN 1 ELSE 0 END ASC, rs.position ASC, m.popularity DESC, m.id ASC"
        else:
            data_joins = joins
            data_params = (*params, limit, offset)
            order_sql = CATALOG_SORT_MODES.get(sort_by, CATALOG_SORT_MODES["popularity"])

        data_join_sql = " ".join(data_joins)
        cur = await self.conn.execute(
            f"SELECT m.* FROM media_items m {data_join_sql} WHERE {where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
            data_params,
        )
        items = [self._row_to_media(r) for r in await cur.fetchall()]
        await self._attach_providers(items, region)
        return {"total": total, "items": items}

    async def pick_date_night_media(
        self,
        *,
        media_type: str,
        user1_interests: str = "",
        user2_interests: str = "",
        provider_id: str | None = None,
        enabled_providers_only: bool = True,
        genre: str | None = None,
        content_rating: str | None = None,
        rating_reason: str | None = None,
        min_rating: float | None = None,
        owned_only: bool = False,
        watchlist_only: bool = False,
        exclude_watched: bool = True,
        exclude_ids: list[str] | None = None,
        region: str = "US",
    ) -> dict[str, Any]:
        """Find one random catalog match blending both partners' interests inside the current Browse view."""
        joins, where, params = await self._build_media_filters(
            media_type=media_type,
            provider_id=provider_id,
            enabled_providers_only=enabled_providers_only,
            genre=genre,
            content_rating=content_rating,
            rating_reason=rating_reason,
            min_rating=min_rating,
            owned_only=owned_only,
            watchlist_only=watchlist_only,
            exclude_watched=exclude_watched,
            region=region,
        )
        join_sql = " ".join(joins)
        where_sql = " AND ".join(where)

        cur = await self.conn.execute(
            f"""
            SELECT m.id, m.title, m.overview, m.genres_json, m.release_year,
                   m.rating, m.vote_count, m.rating_reasons_json
            FROM media_items m {join_sql}
            WHERE {where_sql}
            """,
            params,
        )
        rows = [dict(r) for r in await cur.fetchall()]
        picked = select_date_night_candidate(
            rows,
            user1_interests,
            user2_interests,
            exclude_ids=exclude_ids,
        )
        item = (
            await self.get_media_detail(picked["media_id"], region=region)
            if picked["media_id"]
            else None
        )
        return {
            "item": item,
            "match_tier": picked["match_tier"],
            "matched_user1": picked["matched_user1"],
            "matched_user2": picked["matched_user2"],
            "candidate_count": picked["candidate_count"],
            "cycled": picked["cycled"],
        }

    async def get_media_detail(self, media_id: str, region: str = "US") -> dict[str, Any] | None:
        cur = await self.conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,))
        row = await cur.fetchone()
        if not row:
            return None
        item = self._row_to_media(row)
        await self._attach_providers([item], region)
        return item

    async def upsert_episodes(self, media_id: str, episodes: list[dict[str, Any]]) -> None:
        now = utc_now_iso()
        async with self._write_lock:
            for ep in episodes:
                await self.conn.execute(
                    """
                    INSERT INTO episodes(
                        media_id, season_number, episode_number, tmdb_episode_id,
                        name, overview, still_path, runtime_minutes, air_date, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(media_id, season_number, episode_number) DO UPDATE SET
                        tmdb_episode_id = COALESCE(excluded.tmdb_episode_id, episodes.tmdb_episode_id),
                        name = excluded.name,
                        overview = excluded.overview,
                        still_path = COALESCE(excluded.still_path, episodes.still_path),
                        runtime_minutes = COALESCE(excluded.runtime_minutes, episodes.runtime_minutes),
                        air_date = COALESCE(excluded.air_date, episodes.air_date),
                        updated_at = excluded.updated_at
                    """,
                    (
                        media_id,
                        ep["season_number"],
                        ep["episode_number"],
                        ep.get("tmdb_episode_id"),
                        ep["name"],
                        ep.get("overview", ""),
                        ep.get("still_path"),
                        ep.get("runtime_minutes"),
                        ep.get("air_date"),
                        now,
                    ),
                )
            await self.conn.commit()

    async def get_episodes(self, media_id: str, season_number: int) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            """
            SELECT media_id, season_number, episode_number, tmdb_episode_id,
                   name, overview, still_path, runtime_minutes, air_date, updated_at
            FROM episodes
            WHERE media_id = ? AND season_number = ?
            ORDER BY episode_number ASC
            """,
            (media_id, season_number),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def set_owned_apple_library(self, media_id: str, owned: bool) -> bool:
        async with self._write_lock:
            cur = await self.conn.execute(
                "UPDATE media_items SET owned_apple_library = ? WHERE id = ?",
                (1 if owned else 0, media_id),
            )
            await self.conn.commit()
            return cur.rowcount > 0

    async def set_watchlist(self, media_id: str, in_watchlist: bool) -> bool:
        async with self._write_lock:
            cur = await self.conn.execute(
                "UPDATE media_items SET in_watchlist = ? WHERE id = ?",
                (1 if in_watchlist else 0, media_id),
            )
            await self.conn.commit()
            return cur.rowcount > 0

    async def mark_watchmode_checked(self, media_id: str) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "UPDATE media_items SET watchmode_checked_at = ? WHERE id = ?",
                (utc_now_iso(), media_id),
            )
            await self.conn.commit()

    async def mark_itunes_checked(self, media_id: str) -> None:
        async with self._write_lock:
            await self.conn.execute(
                "UPDATE media_items SET itunes_checked_at = ? WHERE id = ?",
                (utc_now_iso(), media_id),
            )
            await self.conn.commit()

    async def get_catalog_facets(
        self,
        *,
        media_type: str | None = None,
        enabled_providers_only: bool = True,
        owned_only: bool = False,
        watchlist_only: bool = False,
        region: str = "US",
    ) -> dict[str, Any]:
        """Compute available filter options and counts directly from discovered SQLite rows."""
        where, params, enabled_ids = await self._build_catalog_scope(
            media_type=media_type,
            enabled_providers_only=enabled_providers_only,
            owned_only=owned_only,
            watchlist_only=watchlist_only,
            region=region,
        )
        scope_sql = " AND ".join(where)
        enabled_set = set(enabled_ids) if enabled_providers_only else set(await self.get_enabled_provider_ids())

        # 1. Total scope count + star threshold counts
        stats_cur = await self.conn.execute(
            f"""
            SELECT COUNT(*) AS total,
                   COALESCE(SUM(CASE WHEN m.rating >= 6 THEN 1 ELSE 0 END), 0) AS r6,
                   COALESCE(SUM(CASE WHEN m.rating >= 7 THEN 1 ELSE 0 END), 0) AS r7,
                   COALESCE(SUM(CASE WHEN m.rating >= 8 THEN 1 ELSE 0 END), 0) AS r8,
                   COALESCE(SUM(CASE WHEN m.rating >= 9 THEN 1 ELSE 0 END), 0) AS r9
            FROM media_items m
            WHERE {scope_sql}
            """,
            params,
        )
        stats_row = await stats_cur.fetchone()
        total_in_scope = int(stats_row["total"] or 0) if stats_row else 0

        min_ratings: list[dict[str, Any]] = []
        for threshold, col, label in (
            ("6", "r6", "6.0+ Stars"),
            ("7", "r7", "7.0+ Stars"),
            ("8", "r8", "8.0+ Stars"),
            ("9", "r9", "9.0+ Stars"),
        ):
            cnt = int(stats_row[col] or 0) if stats_row else 0
            if cnt > 0:
                min_ratings.append({"value": threshold, "label": label, "count": cnt})

        # 2. Providers present in scope (including Apple TV Owned library union)
        prov_cur = await self.conn.execute(
            f"""
            SELECT ma.provider_id, COUNT(DISTINCT ma.media_id) AS cnt
            FROM media_availability ma
            JOIN media_items m ON m.id = ma.media_id
            WHERE ma.region = ? AND {scope_sql}
            GROUP BY ma.provider_id
            """,
            (region, *params),
        )
        provider_counts: dict[str, int] = {
            r["provider_id"]: int(r["cnt"])
            for r in await prov_cur.fetchall()
            if r["provider_id"] != "youtube"
        }

        apple_cur = await self.conn.execute(
            f"""
            SELECT COUNT(DISTINCT m.id) AS cnt
            FROM media_items m
            WHERE {scope_sql}
              AND (
                m.owned_apple_library = 1
                OR EXISTS (
                  SELECT 1 FROM media_availability ma
                  WHERE ma.media_id = m.id AND ma.region = ? AND ma.provider_id = 'apple_tv'
                )
              )
            """,
            (*params, region),
        )
        apple_row = await apple_cur.fetchone()
        apple_cnt = int(apple_row["cnt"] or 0) if apple_row else 0
        if apple_cnt > 0:
            provider_counts["apple_tv"] = apple_cnt

        providers_out: list[dict[str, Any]] = []
        for pid, cnt in provider_counts.items():
            if cnt <= 0:
                continue
            if enabled_providers_only and enabled_set and pid not in enabled_set:
                if not (pid == "apple_tv" and owned_only):
                    continue
            prov = PROVIDER_BY_ID.get(pid)
            if not prov:
                continue
            providers_out.append(
                {
                    "value": pid,
                    "label": prov.name,
                    "count": cnt,
                    "dot_color": prov.accent_color,
                    "enabled": pid in enabled_set,
                }
            )
        providers_out.sort(key=lambda item: (-item["count"], item["label"].lower()))

        # 3. Genres present in scope
        genre_cur = await self.conn.execute(
            f"""
            SELECT MIN(TRIM(je.value)) AS genre, COUNT(DISTINCT m.id) AS cnt
            FROM media_items m, json_each(m.genres_json) je
            WHERE {scope_sql} AND TRIM(je.value) != ''
            GROUP BY LOWER(TRIM(je.value))
            ORDER BY cnt DESC, genre COLLATE NOCASE ASC
            """,
            params,
        )
        genres_out = [
            {"value": r["genre"], "label": r["genre"], "count": int(r["cnt"])}
            for r in await genre_cur.fetchall()
            if r["genre"] and int(r["cnt"]) > 0
        ]

        # 4. Exact content ratings & dynamic rating ranges present in scope
        cert_cur = await self.conn.execute(
            f"""
            SELECT UPPER(TRIM(m.content_rating)) AS cert, COUNT(*) AS cnt
            FROM media_items m
            WHERE {scope_sql} AND TRIM(m.content_rating) != ''
            GROUP BY UPPER(TRIM(m.content_rating))
            """,
            params,
        )
        cert_counts: dict[str, int] = {
            r["cert"]: int(r["cnt"]) for r in await cert_cur.fetchall() if r["cert"] and int(r["cnt"]) > 0
        }
        scale = _TV_RATING_ORDER if media_type == "tv" else _MOVIE_RATING_ORDER
        ordered_certs = [c for c in scale if c in cert_counts] + sorted(
            c for c in cert_counts if c not in scale
        )
        content_ratings_out = [
            {"value": cert, "label": f"Rated {cert}", "count": cert_counts[cert]}
            for cert in ordered_certs
        ]

        range_defs = (
            (
                ("max:TV-PG", "Up to TV-PG"),
                ("max:TV-14", "Up to TV-14"),
                ("min:TV-PG", "TV-PG & Above"),
                ("min:TV-14", "TV-14 & Above"),
            )
            if media_type == "tv"
            else (
                ("max:PG", "Up to PG (Family)"),
                ("max:PG-13", "Up to PG-13"),
                ("max:R", "Up to R"),
                ("min:PG", "PG & Above"),
                ("min:PG-13", "PG-13 & Above"),
                ("above:R", "Above R"),
            )
        )
        rating_ranges_out: list[dict[str, Any]] = []
        for expr, label in range_defs:
            op, target_certs = _expand_rating_filter(expr, media_type)
            cnt = sum(
                c
                for cert, c in cert_counts.items()
                if (cert not in target_certs if op == "NOT_IN" else cert in target_certs)
            )
            if cnt > 0:
                rating_ranges_out.append({"value": expr, "label": label, "count": cnt})

        # 5. Rating reasons present in scope (with include/exclude match counts)
        reason_cur = await self.conn.execute(
            f"""
            SELECT MIN(TRIM(jr.value)) AS reason, COUNT(DISTINCT m.id) AS cnt
            FROM media_items m, json_each(m.rating_reasons_json) jr
            WHERE {scope_sql} AND TRIM(jr.value) != ''
            GROUP BY LOWER(TRIM(jr.value))
            ORDER BY cnt DESC, reason COLLATE NOCASE ASC
            """,
            params,
        )
        rating_reasons_out = []
        for r in await reason_cur.fetchall():
            reason = r["reason"]
            cnt = int(r["cnt"])
            if reason and cnt > 0:
                rating_reasons_out.append(
                    {
                        "value": reason,
                        "label": reason,
                        "count": cnt,
                        "exclude_count": max(0, total_in_scope - cnt),
                    }
                )

        return {
            "providers": providers_out,
            "genres": genres_out,
            "content_ratings": content_ratings_out,
            "rating_ranges": rating_ranges_out,
            "rating_reasons": rating_reasons_out,
            "min_ratings": min_ratings,
        }

    async def list_items_needing_rating_enrichment(self, limit: int = 10) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            "SELECT id, tmdb_id, media_type FROM media_items WHERE content_rating = '' ORDER BY popularity DESC LIMIT ?",
            (limit,),
        )
        return [dict(r) for r in await cur.fetchall()]

    async def list_items_needing_watchmode_links(self, limit: int = 10) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            """
            SELECT * FROM media_items
            WHERE watchmode_checked_at = ''
            ORDER BY popularity DESC
            LIMIT ?
            """,
            (limit,),
        )
        return [self._row_to_media(r) for r in await cur.fetchall()]

    async def list_items_needing_dtdd_enrichment(self, limit: int = 100) -> list[dict[str, Any]]:
        cur = await self.conn.execute(
            """
            SELECT * FROM media_items
            WHERE COALESCE(dtdd_checked_at, '') = ''
            ORDER BY popularity DESC
            LIMIT ?
            """,
            (limit,),
        )
        return [self._row_to_media(r) for r in await cur.fetchall()]

    async def list_items_needing_apple_tv_links(self, limit: int = 40, region: str = "US") -> list[dict[str, Any]]:
        """Return titles on Apple TV or Apple-TV-Hub providers lacking a cached Apple TV deep link."""
        hub_providers = ("apple_tv", "hulu", "peacock", "paramount_plus", "starz")
        placeholders = ",".join("?" for _ in hub_providers)
        cur = await self.conn.execute(
            f"""
            SELECT DISTINCT m.*
            FROM media_items m
            LEFT JOIN media_availability ma
              ON ma.media_id = m.id AND ma.region = ?
            LEFT JOIN deep_link_cache dl
              ON dl.media_id = m.id AND dl.provider_id = 'apple_tv'
             AND dl.season_number = 0 AND dl.episode_number = 0
            WHERE COALESCE(m.itunes_checked_at, '') = ''
              AND (dl.url IS NULL OR RTRIM(dl.url, '/') = 'https://tv.apple.com')
              AND (m.owned_apple_library = 1 OR ma.provider_id IN ({placeholders}))
            ORDER BY m.popularity DESC
            LIMIT ?
            """,
            (region, *hub_providers, limit),
        )
        return [self._row_to_media(r) for r in await cur.fetchall()]

    async def save_dtdd_advisories(
        self,
        media_id: str,
        dtdd_reasons: list[str],
        *,
        imdb_id: str = "",
    ) -> list[str]:
        """Merge confirmed DTDD advisories with existing rating reasons and mark item checked."""
        async with self._write_lock:
            cur = await self.conn.execute(
                "SELECT rating_reasons_json, imdb_id FROM media_items WHERE id = ?",
                (media_id,),
            )
            row = await cur.fetchone()
            if not row:
                return []

            merged: list[str] = []
            seen_low: set[str] = set()
            for existing_r in json.loads(row["rating_reasons_json"] or "[]"):
                clean = str(existing_r).strip()
                if clean and clean.lower() not in seen_low:
                    seen_low.add(clean.lower())
                    merged.append(clean)
            for new_r in dtdd_reasons:
                clean = str(new_r).strip()
                if clean and clean.lower() not in seen_low:
                    seen_low.add(clean.lower())
                    merged.append(clean)

            final_imdb = imdb_id.strip() or (row["imdb_id"] or "").strip()
            await self.conn.execute(
                """
                UPDATE media_items
                SET rating_reasons_json = ?,
                    imdb_id = ?,
                    dtdd_checked_at = ?
                WHERE id = ?
                """,
                (json.dumps(merged), final_imdb, utc_now_iso(), media_id),
            )
            await self.conn.commit()
            return merged

    async def get_catalog_stats(self) -> dict[str, int]:
        cur = await self.conn.execute(
            """
            SELECT
                COUNT(CASE WHEN media_type = 'movie' THEN 1 END) AS movies,
                COUNT(CASE WHEN media_type = 'tv' THEN 1 END) AS tv_shows,
                COUNT(CASE WHEN owned_apple_library = 1 THEN 1 END) AS owned_apple,
                COUNT(CASE WHEN in_watchlist = 1 THEN 1 END) AS watchlist,
                COUNT(CASE WHEN COALESCE(dtdd_checked_at, '') != '' THEN 1 END) AS dtdd_enriched,
                COUNT(CASE WHEN COALESCE(watchmode_checked_at, '') != '' THEN 1 END) AS watchmode_checked,
                COUNT(CASE WHEN COALESCE(itunes_checked_at, '') != '' THEN 1 END) AS itunes_checked
            FROM media_items
            """
        )
        row = await cur.fetchone()
        cur_ep = await self.conn.execute("SELECT COUNT(*) AS c FROM episodes")
        ep_row = await cur_ep.fetchone()
        cur_dl = await self.conn.execute("SELECT COUNT(*) AS c FROM deep_link_cache")
        dl_row = await cur_dl.fetchone()
        return {
            "movies": row["movies"] if row else 0,
            "tv_shows": row["tv_shows"] if row else 0,
            "owned_apple": row["owned_apple"] if row else 0,
            "watchlist": row["watchlist"] if row else 0,
            "dtdd_enriched": row["dtdd_enriched"] if row else 0,
            "watchmode_checked": row["watchmode_checked"] if row else 0,
            "itunes_checked": row["itunes_checked"] if row else 0,
            "episodes": ep_row["c"] if ep_row else 0,
            "deep_links": dl_row["c"] if dl_row else 0,
        }

    # ------------------------------------------------------------------
    # Deep Links & Play History
    # ------------------------------------------------------------------
    async def get_deep_link(
        self, provider_id: str, media_id: str, season_number: int = 0, episode_number: int = 0
    ) -> dict[str, Any] | None:
        cur = await self.conn.execute(
            """
            SELECT provider_id, media_id, season_number, episode_number, url, resolution_tier, verified, updated_at
            FROM deep_link_cache
            WHERE provider_id = ? AND media_id = ? AND season_number = ? AND episode_number = ?
            """,
            (provider_id, media_id, season_number, episode_number),
        )
        row = await cur.fetchone()
        return dict(row) if row else None

    async def save_deep_link(
        self,
        provider_id: str,
        media_id: str,
        url: str,
        resolution_tier: str,
        season_number: int = 0,
        episode_number: int = 0,
        verified: bool = False,
    ) -> None:
        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO deep_link_cache(
                    provider_id, media_id, season_number, episode_number, url, resolution_tier, verified, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(provider_id, media_id, season_number, episode_number) DO UPDATE SET
                    url = excluded.url,
                    resolution_tier = excluded.resolution_tier,
                    verified = MAX(deep_link_cache.verified, excluded.verified),
                    updated_at = excluded.updated_at
                """,
                (provider_id, media_id, season_number, episode_number, url, resolution_tier, 1 if verified else 0, utc_now_iso()),
            )
            await self.conn.commit()

    async def record_play_history(
        self,
        *,
        device_id: str,
        device_name: str,
        media_type: str,
        media_id: str,
        title: str,
        subtitle: str,
        provider_id: str,
        launch_url: str,
        launch_method: str,
    ) -> None:
        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO play_history(
                    device_id, device_name, media_type, media_id, title, subtitle,
                    provider_id, launch_url, launch_method, launched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (device_id, device_name, media_type, media_id, title, subtitle, provider_id, launch_url, launch_method, utc_now_iso()),
            )
            await self.conn.commit()

    async def list_play_history(self, limit: int = 25) -> list[dict[str, Any]]:
        cur = await self.conn.execute("SELECT * FROM play_history ORDER BY launched_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in await cur.fetchall()]

    async def record_date_night_history(
        self,
        *,
        media_id: str,
        media_type: str,
        user1_interests: str,
        user2_interests: str,
        match_tier: str,
        matched_user1: list[str],
        matched_user2: list[str],
    ) -> None:
        async with self._write_lock:
            await self.conn.execute(
                """
                INSERT INTO date_night_history(
                    media_id, media_type, user1_interests, user2_interests,
                    match_tier, matched_user1_json, matched_user2_json, rolled_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(media_id) DO UPDATE SET
                    media_type = excluded.media_type,
                    user1_interests = excluded.user1_interests,
                    user2_interests = excluded.user2_interests,
                    match_tier = excluded.match_tier,
                    matched_user1_json = excluded.matched_user1_json,
                    matched_user2_json = excluded.matched_user2_json,
                    rolled_at = excluded.rolled_at
                """,
                (
                    media_id,
                    media_type,
                    user1_interests.strip(),
                    user2_interests.strip(),
                    match_tier,
                    json.dumps(matched_user1),
                    json.dumps(matched_user2),
                    utc_now_iso(),
                ),
            )
            await self.conn.commit()

    async def list_date_night_history(
        self,
        *,
        media_type: str | None = None,
        limit: int = 25,
        region: str = "US",
    ) -> list[dict[str, Any]]:
        where = ["d.media_type = ?"] if media_type in {"movie", "tv"} else []
        params: list[Any] = [media_type] if where else []
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""

        cur = await self.conn.execute(
            f"""
            SELECT d.media_id AS dn_media_id,
                   d.media_type AS dn_media_type,
                   d.user1_interests,
                   d.user2_interests,
                   d.match_tier,
                   d.matched_user1_json,
                   d.matched_user2_json,
                   d.rolled_at,
                   EXISTS(SELECT 1 FROM play_history ph WHERE ph.media_id = d.media_id) AS watched,
                   m.*
            FROM date_night_history d
            JOIN media_items m ON m.id = d.media_id
            {where_sql}
            ORDER BY d.rolled_at DESC
            LIMIT ?
            """,
            (*params, limit),
        )
        rows = await cur.fetchall()
        if not rows:
            return []

        items = [self._row_to_media(r) for r in rows]
        await self._attach_providers(items, region)
        by_id = {it["id"]: it for it in items}

        return [
            {
                "media_id": r["dn_media_id"],
                "media_type": r["dn_media_type"],
                "user1_interests": r["user1_interests"],
                "user2_interests": r["user2_interests"],
                "match_tier": r["match_tier"],
                "matched_user1": json.loads(r["matched_user1_json"] or "[]"),
                "matched_user2": json.loads(r["matched_user2_json"] or "[]"),
                "watched": bool(r["watched"]),
                "rolled_at": r["rolled_at"],
                "item": by_id[r["dn_media_id"]],
            }
            for r in rows
            if r["dn_media_id"] in by_id
        ]

    async def delete_date_night_history(
        self,
        *,
        media_id: str | None = None,
        media_type: str | None = None,
    ) -> int:
        async with self._write_lock:
            if media_id:
                cur = await self.conn.execute("DELETE FROM date_night_history WHERE media_id = ?", (media_id,))
            elif media_type in {"movie", "tv"}:
                cur = await self.conn.execute("DELETE FROM date_night_history WHERE media_type = ?", (media_type,))
            else:
                cur = await self.conn.execute("DELETE FROM date_night_history")
            await self.conn.commit()
            return cur.rowcount

    async def has_random_sort_order(self, client_id: str) -> bool:
        clean_client = client_id.strip()
        if not clean_client:
            return False
        cur = await self.conn.execute(
            "SELECT 1 FROM random_sort_orders WHERE client_id = ? LIMIT 1",
            (clean_client,),
        )
        return (await cur.fetchone()) is not None

    async def regenerate_random_sort_order(self, client_id: str) -> int:
        """Build and save a full-DB random permutation uniquely for one client device."""
        clean_client = client_id.strip()
        if not clean_client:
            raise ValueError("client_id is required for random sort")
        cur = await self.conn.execute("SELECT id FROM media_items")
        media_ids = [row["id"] for row in await cur.fetchall()]
        random.Random(secrets.randbits(256)).shuffle(media_ids)

        async with self._write_lock:
            await self.conn.execute(
                "DELETE FROM random_sort_orders WHERE client_id = ?",
                (clean_client,),
            )
            if media_ids:
                await self.conn.executemany(
                    "INSERT INTO random_sort_orders(client_id, media_id, position) VALUES (?, ?, ?)",
                    [(clean_client, mid, pos) for pos, mid in enumerate(media_ids)],
                )
            await self.conn.commit()
        return len(media_ids)

    async def release_random_sort_order(self, client_id: str) -> int:
        """Delete one client device's saved random sort order from SQLite."""
        clean_client = client_id.strip()
        if not clean_client:
            return 0
        async with self._write_lock:
            cur = await self.conn.execute(
                "DELETE FROM random_sort_orders WHERE client_id = ?",
                (clean_client,),
            )
            await self.conn.commit()
            return cur.rowcount
