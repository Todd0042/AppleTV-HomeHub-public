"""REST endpoints for household provider configuration, missing-app preflight, and stream launching."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..cluster import ClusterController
from ..providers.deeplinks import MissingAppError
from ..providers.registry import PROVIDER_BY_ID, app_store_url_for_provider
from ..state import HomeHubContainer, get_cluster, get_hub

router = APIRouter(prefix="/api/providers", tags=["providers"])


class ProviderToggleRequest(BaseModel):
    enabled: bool


class LaunchStreamRequest(BaseModel):
    device_id: str
    provider_id: str
    media_id: str = ""
    title: str = ""
    subtitle: str = ""
    media_type: str = "movie"
    season_number: int = 0
    episode_number: int = 0
    youtube_video_id: str | None = None
    skip_app_check: bool = False


class OpenAppStoreRequest(BaseModel):
    device_id: str
    provider_id: str


class DeepLinkTestRequest(BaseModel):
    device_id: str
    target_url: str = Field(..., min_length=1, max_length=1024)
    save_provider_id: str | None = None
    save_media_id: str | None = None
    season_number: int = 0
    episode_number: int = 0


@router.get("")
async def get_providers_matrix(hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    return await hub.repo.get_household_providers_matrix()


@router.put("/{provider_id}")
async def update_household_provider(
    provider_id: str,
    payload: ProviderToggleRequest,
    hub: HomeHubContainer = Depends(get_hub),
    cluster: ClusterController = Depends(get_cluster),
) -> dict[str, Any]:
    if provider_id not in PROVIDER_BY_ID:
        raise HTTPException(status_code=404, detail=f"Unsupported provider '{provider_id}'.")
    await hub.repo.set_household_provider(provider_id, payload.enabled, source="manual")
    cluster.schedule_db_push()
    return await hub.repo.get_household_providers_matrix()


@router.get("/preflight")
async def preflight_device_app(
    device_id: str = Query(...),
    provider_id: str = Query(...),
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    dev = await hub.repo.get_device(device_id)
    if not dev:
        raise HTTPException(status_code=404, detail="Device not found.")
    prov = PROVIDER_BY_ID.get(provider_id)
    if not prov:
        raise HTTPException(status_code=404, detail="Provider not supported.")
    supports_apps = "app_list" in dev["capabilities"]
    installed = await hub.repo.get_installed_bundle_for_provider(device_id, provider_id)
    return {
        "device_id": device_id,
        "device_name": dev["name"],
        "provider_id": provider_id,
        "provider_name": prov.name,
        "supports_app_check": supports_apps,
        "installed": bool(installed) or not supports_apps,
        "bundle_id": installed["bundle_id"] if installed else None,
        "app_store_url": app_store_url_for_provider(provider_id),
    }


@router.post("/open-app-store")
async def open_app_store_for_provider(
    payload: OpenAppStoreRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    prov = PROVIDER_BY_ID.get(payload.provider_id)
    if not prov:
        raise HTTPException(status_code=404, detail="Provider not found.")
    store_url = app_store_url_for_provider(payload.provider_id)
    try:
        snap = await hub.devices.launch_target(payload.device_id, store_url)
        return {"ok": True, "launched": store_url, "status": snap.to_dict()}
    except Exception:
        # Fallback to opening the App Store root app if deep URL is rejected by tvOS build
        snap = await hub.devices.launch_target(payload.device_id, "com.apple.TVAppStore")
        return {"ok": True, "launched": "com.apple.TVAppStore", "status": snap.to_dict()}


@router.post("/launch")
async def launch_media_stream(
    payload: LaunchStreamRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> Any:
    region = await hub.sync_worker.get_watch_region()
    try:
        return await hub.deeplinks.launch_media(
            device_id=payload.device_id,
            provider_id=payload.provider_id,
            media_id=payload.media_id,
            title=payload.title,
            subtitle=payload.subtitle,
            media_type=payload.media_type,
            season_number=payload.season_number,
            episode_number=payload.episode_number,
            youtube_video_id=payload.youtube_video_id,
            region=region,
            skip_app_check=payload.skip_app_check,
        )
    except MissingAppError as exc:
        return JSONResponse(
            status_code=409,
            content={
                "error": "missing_app",
                "message": str(exc),
                "device_id": exc.device_id,
                "device_name": exc.device_name,
                "provider_id": exc.provider_id,
                "provider_name": exc.provider_name,
                "app_store_url": exc.app_store_url,
            },
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/deep-link-test")
async def test_deep_link(
    payload: DeepLinkTestRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    try:
        snap = await hub.devices.launch_target(payload.device_id, payload.target_url.strip())
        if payload.save_provider_id and payload.save_media_id:
            await hub.repo.save_deep_link(
                payload.save_provider_id,
                payload.save_media_id,
                payload.target_url.strip(),
                resolution_tier="manual_verified",
                season_number=payload.season_number,
                episode_number=payload.episode_number,
                verified=True,
            )
        return {"ok": True, "launched": payload.target_url.strip(), "status": snap.to_dict()}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
