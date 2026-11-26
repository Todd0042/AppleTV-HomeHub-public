"""Runtime settings, masked API key storage, cluster status, and health diagnostics."""

from __future__ import annotations

import asyncio
import shutil
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel

from ..cluster import ClusterController
from ..db.repository import CATALOG_SORT_MODES
from ..state import HomeHubContainer, get_cluster, get_hub

router = APIRouter(prefix="/api", tags=["settings"])


class ClusterHandoffRequest(BaseModel):
    target_peer: str | None = None


def _mask_secret(raw: str) -> str:
    val = raw.strip()
    if not val:
        return ""
    if len(val) <= 6:
        return "•" * len(val)
    return "•" * 8 + val[-4:]


class SettingsUpdateRequest(BaseModel):
    tmdb_api_key: str | None = None
    watchmode_api_key: str | None = None
    dtdd_api_key: str | None = None
    watch_region: str | None = None
    sync_paused: bool | None = None
    catalog_sort_by: str | None = None


@router.get("/health")
async def health(cluster: ClusterController = Depends(get_cluster)) -> dict[str, Any]:
    return await cluster.health_payload()


@router.get("/cluster/status")
async def cluster_status(cluster: ClusterController = Depends(get_cluster)) -> dict[str, Any]:
    return await cluster.cluster_status_payload()


@router.post("/cluster/handoff")
async def cluster_handoff(
    payload: ClusterHandoffRequest | None = Body(default=None),
    cluster: ClusterController = Depends(get_cluster),
) -> dict[str, Any]:
    """Gracefully demote this active node to standby so the selected healthy standby peer takes over."""
    if not cluster.cluster_enabled:
        raise HTTPException(status_code=400, detail="Failover peers are not configured.")
    if cluster.role != "active":
        raise HTTPException(status_code=409, detail="This server is not currently active.")
    await cluster.probe_peer(force=True)
    target = cluster.best_handoff_peer(payload.target_peer if payload else None)
    if target is None:
        raise HTTPException(
            status_code=409,
            detail="No standby peer is online and ready; refusing handoff to avoid downtime.",
        )

    target_url = str(target.get("primary_url") or target.get("url") or "")
    cluster.handoff_target_url = target_url

    async def _delayed_demote() -> None:
        await asyncio.sleep(0.15)
        await cluster.execute_handoff(target_url)

    asyncio.create_task(_delayed_demote())
    return {
        "ok": True,
        "message": f"Handing off to {target.get('hostname') or target_url}…",
        "peer_url": target_url,
    }


@router.post("/cluster/accept-handoff")
async def cluster_accept_handoff(cluster: ClusterController = Depends(get_cluster)) -> dict[str, Any]:
    """Promote this standby node immediately during a planned cluster handoff."""
    if not cluster.cluster_enabled:
        raise HTTPException(status_code=400, detail="Cluster failover is not enabled.")
    await cluster.promote_to_active(reason="targeted_handoff", pull_first=True)
    return {"ok": True, "role": cluster.role, "primary_url": cluster.primary_url()}


@router.get("/settings")
async def get_settings_summary(
    hub: HomeHubContainer = Depends(get_hub),
    cluster: ClusterController = Depends(get_cluster),
) -> dict[str, Any]:
    tmdb_key = await hub.sync_worker.get_tmdb_key()
    watchmode_key = (await hub.repo.get_setting("watchmode_api_key", "")) or hub.settings.watchmode_api_key
    dtdd_key = await hub.sync_worker.get_dtdd_key()
    region = await hub.sync_worker.get_watch_region()
    sync_paused = await hub.sync_worker.is_paused()
    catalog_sort_raw = await hub.repo.get_setting("catalog_sort_by", "popularity")
    catalog_sort_by = catalog_sort_raw if catalog_sort_raw in CATALOG_SORT_MODES else "popularity"
    port = hub.settings.port
    lan_urls = cluster.compute_lan_urls()
    return {
        "has_tmdb_key": bool(tmdb_key),
        "tmdb_key_masked": _mask_secret(tmdb_key),
        "has_watchmode_key": bool(watchmode_key.strip()),
        "watchmode_key_masked": _mask_secret(watchmode_key),
        "has_dtdd_key": bool(dtdd_key),
        "dtdd_key_masked": _mask_secret(dtdd_key),
        "watch_region": region,
        "sync_paused": sync_paused,
        "catalog_sort_by": catalog_sort_by,
        "mock_mode": hub.settings.mock_mode,
        "port": port,
        "lan_urls": lan_urls,
        "qr_available": bool(shutil.which("qrencode")),
        "data_dir": str(hub.settings.data_dir),
        "cluster": await cluster.cluster_status_payload(),
    }


@router.get("/lan-qr")
async def get_lan_qr_svg(
    url: str | None = Query(default=None),
    cluster: ClusterController = Depends(get_cluster),
    hub: HomeHubContainer = Depends(get_hub),
) -> Response:
    """Render an SVG QR code for one of this server's active LAN URLs using host qrencode."""
    allowed_urls = cluster.compute_lan_urls()
    if not allowed_urls:
        raise HTTPException(status_code=404, detail="No LAN URLs available.")

    target_url = (url or allowed_urls[0]).strip()
    if target_url not in allowed_urls:
        raise HTTPException(
            status_code=400,
            detail="Requested URL is not an active HomeHub LAN URL.",
        )

    qrencode_bin = shutil.which("qrencode")
    if not qrencode_bin:
        raise HTTPException(status_code=503, detail="qrencode is not installed on the host.")

    proc = await asyncio.create_subprocess_exec(
        qrencode_bin,
        "-t",
        "SVG",
        "-m",
        "2",
        "-l",
        "M",
        "-o",
        "-",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(
        proc.communicate(input=target_url.encode("utf-8")),
        timeout=5.0,
    )
    if proc.returncode != 0 or not stdout:
        err_msg = stderr.decode("utf-8", errors="ignore").strip() or "qrencode exited non-zero"
        raise HTTPException(status_code=500, detail=f"QR code generation failed: {err_msg}")

    return Response(
        content=stdout,
        media_type="image/svg+xml",
        headers={"Cache-Control": "no-store"},
    )


@router.put("/settings")
async def update_settings(
    payload: SettingsUpdateRequest,
    request: Request,
    hub: HomeHubContainer = Depends(get_hub),
    cluster: ClusterController = Depends(get_cluster),
) -> dict[str, Any]:
    if payload.tmdb_api_key is not None:
        await hub.repo.set_setting("tmdb_api_key", payload.tmdb_api_key.strip())
    if payload.watchmode_api_key is not None:
        await hub.repo.set_setting("watchmode_api_key", payload.watchmode_api_key.strip())
    if payload.dtdd_api_key is not None:
        await hub.repo.set_setting("dtdd_api_key", payload.dtdd_api_key.strip())
    if payload.watch_region is not None and payload.watch_region.strip():
        await hub.repo.set_setting("watch_region", payload.watch_region.strip().upper()[:2])
    if payload.sync_paused is not None:
        await hub.repo.set_setting("sync_paused", "1" if payload.sync_paused else "0")
    if payload.catalog_sort_by is not None:
        clean_sort = payload.catalog_sort_by.strip()
        if clean_sort not in CATALOG_SORT_MODES:
            raise HTTPException(status_code=400, detail="Unsupported catalog sort mode.")
        await hub.repo.set_setting("catalog_sort_by", clean_sort)

    await hub.sync_worker.refresh_state_flags()
    cluster.schedule_db_push()
    return await get_settings_summary(hub, cluster)
