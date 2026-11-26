"""WebSocket hub for real-time Apple TV status updates and low-latency remote/touchpad events."""

from __future__ import annotations

from urllib.parse import urlparse

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..atv.models import RemoteButton
from ..security import is_allowed_host, is_lan_ip, parse_extra_hosts
from ..state import HomeHubContainer

router = APIRouter(tags=["websocket"])


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    cluster = getattr(ws.app.state, "cluster", None)
    hub: HomeHubContainer | None = cluster.hub if cluster is not None else getattr(ws.app.state, "hub", None)
    settings = cluster.settings if cluster is not None else (hub.settings if hub is not None else None)

    client_host = ws.client.host if ws.client else ""
    extra = parse_extra_hosts(settings.extra_trusted_hosts) if settings else set()
    origin = ws.headers.get("origin")
    origin_ok = True
    if origin and origin != "null":
        origin_host = urlparse(origin).hostname or ""
        origin_ok = is_allowed_host(origin_host, extra)

    if not is_lan_ip(client_host) or not origin_ok:
        await ws.close(code=1008)
        return

    if hub is None or (cluster is not None and cluster.role != "active"):
        await ws.close(code=1012, reason="Server is in standby mode")
        return

    await ws.accept()
    await hub.ws_hub.add(ws)
    try:
        devices = await hub.repo.list_devices()
        statuses = await hub.devices.get_all_statuses()
        await ws.send_json(
            {
                "type": "devices_snapshot",
                "devices": devices,
                "statuses": statuses,
                "controller_counts": hub.ws_hub.get_controller_counts(),
            }
        )

        while True:
            msg = await ws.receive_json()
            msg_type = msg.get("type")
            if msg_type == "ping":
                await ws.send_json({"type": "pong"})
            elif msg_type == "select_device":
                device_id = str(msg.get("device_id") or "").strip()
                if device_id and await hub.repo.get_device(device_id):
                    if await hub.ws_hub.set_client_device(ws, device_id):
                        await hub.devices.broadcast_devices_changed()
            elif msg_type == "swipe":
                device_id = msg.get("device_id")
                dx = float(msg.get("dx", 0.0))
                dy = float(msg.get("dy", 0.0))
                dur = int(msg.get("duration_ms", 140))
                if device_id:
                    try:
                        await hub.devices.send_swipe(device_id, dx, dy, duration_ms=dur)
                    except Exception as exc:
                        await ws.send_json({"type": "error", "message": str(exc)})
            elif msg_type == "button":
                device_id = msg.get("device_id")
                btn_raw = msg.get("button")
                action = msg.get("action", "tap")
                if device_id and btn_raw:
                    try:
                        btn = RemoteButton(btn_raw)
                        await hub.devices.send_button(device_id, btn, action=action)
                    except Exception as exc:
                        await ws.send_json({"type": "error", "message": str(exc)})
    except WebSocketDisconnect:
        pass
    finally:
        if await hub.ws_hub.remove(ws):
            await hub.devices.broadcast_devices_changed()
