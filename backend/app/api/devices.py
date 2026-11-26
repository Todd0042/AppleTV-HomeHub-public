"""REST endpoints for Apple TV LAN discovery, PIN pairing, and device inventory."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..atv.models import PairFinishRequest
from ..cluster import ClusterController
from ..state import HomeHubContainer, get_cluster, get_hub

router = APIRouter(prefix="/api/devices", tags=["devices"])


class ScanRequest(BaseModel):
    hosts: list[str] | None = None
    timeout: int = Field(default=4, ge=1, le=15)


class RenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)


class CancelPairRequest(BaseModel):
    session_id: str


@router.get("")
async def list_devices(hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    devices = await hub.repo.list_devices()
    statuses = await hub.devices.get_all_statuses()
    active = next((d["id"] for d in devices if d["is_active"]), devices[0]["id"] if devices else None)
    controller_counts = hub.ws_hub.get_controller_counts()
    return {
        "devices": devices,
        "statuses": statuses,
        "active_device_id": active,
        "controller_counts": controller_counts,
    }


@router.post("/scan")
async def scan_devices(
    payload: ScanRequest | None = None,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    req = payload or ScanRequest()
    clean_hosts = [h.strip() for h in req.hosts if h.strip()] if req.hosts else None
    found = await hub.devices.scan_network(hosts=clean_hosts, timeout=req.timeout)
    statuses = await hub.devices.get_all_statuses()
    return {"discovered": found, "statuses": statuses}


@router.post("/{device_id}/pair/start")
async def start_pairing(device_id: str, hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    dev = await hub.repo.get_device(device_id)
    address = dev["address"] if dev else None
    try:
        info = await hub.adapter.start_pairing(device_id, address=address)
        return info.model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to initiate pairing: {exc}") from exc


@router.post("/{device_id}/pair/finish")
async def finish_pairing(
    device_id: str,
    payload: PairFinishRequest,
    hub: HomeHubContainer = Depends(get_hub),
    cluster: ClusterController = Depends(get_cluster),
) -> dict[str, Any]:
    try:
        dev = await hub.devices.finish_pairing(payload.session_id, device_id, payload.pin)
        statuses = await hub.devices.get_all_statuses()
        apps = await hub.repo.get_device_apps(device_id)
        cluster.schedule_db_push()
        return {"device": dev, "status": statuses.get(device_id), "apps": apps}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Pairing failed: {exc}") from exc


@router.post("/{device_id}/pair/cancel")
async def cancel_pairing(
    device_id: str,
    payload: CancelPairRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, bool]:
    await hub.adapter.cancel_pairing(payload.session_id)
    return {"ok": True}


@router.post("/{device_id}/activate")
async def activate_device(device_id: str, hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    ok = await hub.repo.set_active_device(device_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Device not found.")
    await hub.devices.broadcast_devices_changed()
    return {"ok": True, "active_device_id": device_id}


@router.patch("/{device_id}")
async def rename_device(
    device_id: str,
    payload: RenameRequest,
    hub: HomeHubContainer = Depends(get_hub),
    cluster: ClusterController = Depends(get_cluster),
) -> dict[str, Any]:
    ok = await hub.repo.rename_device(device_id, payload.name)
    if not ok:
        raise HTTPException(status_code=404, detail="Device not found.")
    await hub.devices.broadcast_devices_changed()
    cluster.schedule_db_push()
    return {"ok": True, "device": await hub.repo.get_device(device_id)}


@router.delete("/{device_id}")
async def remove_device(
    device_id: str,
    hub: HomeHubContainer = Depends(get_hub),
    cluster: ClusterController = Depends(get_cluster),
) -> dict[str, bool]:
    await hub.adapter.disconnect(device_id)
    ok = await hub.repo.delete_device(device_id)
    if ok:
        cluster.schedule_db_push()
    if not ok:
        raise HTTPException(status_code=404, detail="Device not found.")
    await hub.repo.sync_household_providers_from_apps()
    await hub.devices.broadcast_devices_changed()
    return {"ok": True}


@router.post("/{device_id}/reconnect")
async def reconnect_device(device_id: str, hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    try:
        snap = await hub.devices.connect_device(device_id)
        return {"status": snap.to_dict()}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{device_id}/apps")
async def get_device_apps(device_id: str, hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    dev = await hub.repo.get_device(device_id)
    if not dev:
        raise HTTPException(status_code=404, detail="Device not found.")
    apps = await hub.repo.get_device_apps(device_id)
    return {"device_id": device_id, "supports_apps": "app_list" in dev["capabilities"], "apps": apps}


@router.post("/{device_id}/apps/rescan")
async def rescan_device_apps(device_id: str, hub: HomeHubContainer = Depends(get_hub)) -> dict[str, Any]:
    try:
        apps = await hub.devices.sync_device_apps(device_id)
        matrix = await hub.repo.get_household_providers_matrix()
        return {"device_id": device_id, "apps": apps, "providers": matrix["providers"]}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
