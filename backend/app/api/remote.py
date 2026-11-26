"""REST endpoints for remote button control, touchpad swipes, volume, keyboard bridge, and direct app launch."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..atv.models import KeyboardTextRequest, LaunchAppRequest, RemoteActionRequest
from ..state import HomeHubContainer, get_hub

router = APIRouter(prefix="/api/remote", tags=["remote"])


class VolumeRequest(BaseModel):
    level: float = Field(..., ge=0.0, le=100.0)


@router.post("/{device_id}/button")
async def send_button(
    device_id: str,
    payload: RemoteActionRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    try:
        if payload.button is not None:
            snap = await hub.devices.send_button(device_id, payload.button, action=payload.action)
            return {"ok": True, "status": snap.to_dict()}
        if payload.swipe_dx is not None and payload.swipe_dy is not None:
            await hub.devices.send_swipe(
                device_id, payload.swipe_dx, payload.swipe_dy, duration_ms=payload.duration_ms
            )
            return {"ok": True}
        raise HTTPException(status_code=422, detail="Provide either 'button' or 'swipe_dx'/'swipe_dy'.")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/{device_id}/swipe")
async def send_swipe(
    device_id: str,
    payload: RemoteActionRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, bool]:
    if payload.swipe_dx is None or payload.swipe_dy is None:
        raise HTTPException(status_code=422, detail="swipe_dx and swipe_dy are required.")
    try:
        await hub.devices.send_swipe(
            device_id, payload.swipe_dx, payload.swipe_dy, duration_ms=payload.duration_ms
        )
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/{device_id}/volume")
async def set_volume(
    device_id: str,
    payload: VolumeRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    try:
        snap = await hub.devices.set_volume(device_id, payload.level)
        return {"ok": True, "status": snap.to_dict()}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/{device_id}/text")
async def send_keyboard_text(
    device_id: str,
    payload: KeyboardTextRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    try:
        snap = await hub.devices.send_text(device_id, payload.text, mode=payload.mode)
        return {"ok": True, "status": snap.to_dict()}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/{device_id}/launch")
async def launch_app(
    device_id: str,
    payload: LaunchAppRequest,
    hub: HomeHubContainer = Depends(get_hub),
) -> dict[str, Any]:
    try:
        snap = await hub.devices.launch_target(device_id, payload.target)
        return {"ok": True, "status": snap.to_dict()}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
