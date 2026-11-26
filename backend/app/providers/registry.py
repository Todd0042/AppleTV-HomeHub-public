"""Declarative streaming provider registry for AppleTV-HomeHub.

Scoped strictly to Todd's 11 active household streaming providers for v1.
Designed as data-driven metadata so additional providers can be appended cleanly later.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True, slots=True)
class ProviderDefinition:
    """Metadata describing a supported tvOS streaming provider."""

    id: str
    name: str
    bundle_ids: tuple[str, ...]
    name_aliases: tuple[str, ...]
    tmdb_provider_ids: tuple[int, ...]
    watchmode_source_ids: tuple[int, ...]
    app_store_id: str
    url_scheme: str
    accent_color: str
    short_label: str
    supports_free: bool = False
    supports_purchased: bool = False
    prefer_apple_tv_hub: bool = False
    app_launch_only_on_web_url: bool = False


PROVIDERS: tuple[ProviderDefinition, ...] = (
    ProviderDefinition(
        id="netflix",
        name="Netflix",
        bundle_ids=("com.netflix.Netflix",),
        name_aliases=("netflix",),
        tmdb_provider_ids=(8, 1796),
        watchmode_source_ids=(203, 440),
        app_store_id="363590051",
        url_scheme="nflx://",
        accent_color="#E50914",
        short_label="NF",
        app_launch_only_on_web_url=True,
    ),
    ProviderDefinition(
        id="youtube",
        name="YouTube",
        bundle_ids=("com.google.ios.youtube",),
        name_aliases=("youtube",),
        tmdb_provider_ids=(),
        watchmode_source_ids=(345, 368, 369, 344),
        app_store_id="544007664",
        url_scheme="youtube://",
        accent_color="#FF0033",
        short_label="YT",
        supports_free=True,
    ),
    ProviderDefinition(
        id="tubi",
        name="Tubi",
        bundle_ids=("com.tubi.tubitv", "com.adrise.tubitv"),
        name_aliases=("tubi", "tubi tv"),
        tmdb_provider_ids=(73,),
        watchmode_source_ids=(296,),
        app_store_id="886445756",
        url_scheme="tubitv://",
        accent_color="#FA382F",
        short_label="TB",
        supports_free=True,
    ),
    ProviderDefinition(
        id="apple_tv",
        name="Apple TV",
        bundle_ids=("com.apple.TVWatchList", "com.apple.TVShows", "com.apple.TVMovies"),
        name_aliases=("apple tv", "tv", "apple tv+"),
        tmdb_provider_ids=(350, 2),
        watchmode_source_ids=(371, 522, 349),
        app_store_id="1174078549",
        url_scheme="videos://",
        accent_color="#EAECEF",
        short_label="ATV",
        supports_purchased=True,
    ),
    ProviderDefinition(
        id="hulu",
        name="Hulu",
        bundle_ids=("com.hulu.plus",),
        name_aliases=("hulu",),
        tmdb_provider_ids=(15,),
        watchmode_source_ids=(157,),
        app_store_id="376510438",
        url_scheme="hulu://",
        accent_color="#1CE783",
        short_label="HL",
        prefer_apple_tv_hub=True,
    ),
    ProviderDefinition(
        id="disney_plus",
        name="Disney+",
        bundle_ids=("com.disney.disneyplus",),
        name_aliases=("disney+", "disney plus", "disneyplus"),
        tmdb_provider_ids=(337,),
        watchmode_source_ids=(372, 634),
        app_store_id="1446075923",
        url_scheme="disneyplus://",
        accent_color="#113CCF",
        short_label="D+",
    ),
    ProviderDefinition(
        id="starz",
        name="Starz",
        bundle_ids=("com.starz.starzplay", "com.starz.Starz", "com.starz.encore"),
        name_aliases=("starz",),
        tmdb_provider_ids=(43, 1855),
        watchmode_source_ids=(232,),
        app_store_id="550221096",
        url_scheme="starz://",
        accent_color="#00B5B8",
        short_label="STZ",
        prefer_apple_tv_hub=True,
    ),
    ProviderDefinition(
        id="paramount_plus",
        name="Paramount+",
        bundle_ids=("com.cbsvideo.app", "com.cbs.app", "com.cbs.ott", "com.viacom.paramountplus"),
        name_aliases=("paramount+", "paramount plus", "paramount"),
        tmdb_provider_ids=(531, 1853, 582),
        watchmode_source_ids=(444, 455),
        app_store_id="530168168",
        url_scheme="cbs://",
        accent_color="#0064FF",
        short_label="P+",
        prefer_apple_tv_hub=True,
    ),
    ProviderDefinition(
        id="pluto_tv",
        name="Pluto TV",
        bundle_ids=("tv.pluto.ios", "tv.pluto.PlutoTV"),
        name_aliases=("pluto tv", "plutotv", "pluto"),
        tmdb_provider_ids=(300,),
        watchmode_source_ids=(391,),
        app_store_id="751712884",
        url_scheme="plutotv://",
        accent_color="#FFF200",
        short_label="PL",
        supports_free=True,
    ),
    ProviderDefinition(
        id="peacock",
        name="Peacock",
        bundle_ids=("com.peacocktv.peacock", "com.nbcuni.peacock"),
        name_aliases=("peacock", "peacock tv"),
        tmdb_provider_ids=(386, 387),
        watchmode_source_ids=(388, 389),
        app_store_id="1508186374",
        url_scheme="peacock://",
        accent_color="#F5B800",
        short_label="PC",
        prefer_apple_tv_hub=True,
    ),
    ProviderDefinition(
        id="prime_video",
        name="Prime Video",
        bundle_ids=("com.amazon.aiv.AIVApp", "com.amazon.AmazonVideo"),
        name_aliases=("prime video", "amazon prime video", "amazon video"),
        tmdb_provider_ids=(9, 10, 119, 2100),
        watchmode_source_ids=(26, 25, 24),
        app_store_id="545519333",
        url_scheme="aiv://",
        accent_color="#00A8E1",
        short_label="PV",
    ),
)

PROVIDER_BY_ID: dict[str, ProviderDefinition] = {p.id: p for p in PROVIDERS}

_TMDB_TO_PROVIDER: dict[int, str] = {}
for _prov in PROVIDERS:
    for _tmdb_id in _prov.tmdb_provider_ids:
        _TMDB_TO_PROVIDER[_tmdb_id] = _prov.id

_WATCHMODE_TO_PROVIDER: dict[int, str] = {}
for _prov in PROVIDERS:
    for _wm_id in _prov.watchmode_source_ids:
        _WATCHMODE_TO_PROVIDER[_wm_id] = _prov.id


def match_installed_app_to_provider(bundle_id: str, app_name: str) -> str | None:
    """Resolve an Apple TV installed app (bundle ID or display name) to a supported provider ID."""
    norm_bundle = bundle_id.strip().lower()
    norm_name = app_name.strip().lower()

    for provider in PROVIDERS:
        if any(norm_bundle == bid.lower() for bid in provider.bundle_ids):
            return provider.id

    for provider in PROVIDERS:
        if norm_name in provider.name_aliases:
            return provider.id

    return None


def provider_for_tmdb_id(tmdb_provider_id: int) -> str | None:
    """Map a TMDB watch provider ID to our internal provider ID, or None if unsupported."""
    return _TMDB_TO_PROVIDER.get(tmdb_provider_id)


def provider_for_watchmode_id(source_id: int) -> str | None:
    """Map a Watchmode source ID to our internal provider ID, or None if unsupported."""
    return _WATCHMODE_TO_PROVIDER.get(source_id)


def tmdb_ids_for_providers(provider_ids: Iterable[str]) -> list[int]:
    """Return unique TMDB watch provider IDs for the given enabled provider IDs."""
    seen: list[int] = []
    for pid in provider_ids:
        provider = PROVIDER_BY_ID.get(pid)
        if not provider:
            continue
        for tmdb_id in provider.tmdb_provider_ids:
            if tmdb_id not in seen:
                seen.append(tmdb_id)
    return seen


def app_store_url_for_provider(provider_id: str) -> str:
    """Return tvOS App Store deep link URL for installing a missing provider app."""
    provider = PROVIDER_BY_ID.get(provider_id)
    if not provider or not provider.app_store_id:
        return "com.apple.TVAppStore"
    return f"itms-apps://apps.apple.com/us/app/id{provider.app_store_id}"
