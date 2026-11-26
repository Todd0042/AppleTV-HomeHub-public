"""Persistent Apple TV connection manager, auto-reconnect loop, and WebSocket hub."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict
from typing import Any

from fastapi import WebSocket

from ..db.repository import DatabaseRepository
from .adapter import AppleTVAdapter
from .models import NowPlayingSnapshot, RemoteButton

logger = logging.getLogger(__name__)


class WebSocketHub:
    """Manages active WebSocket clients and broadcasts live device status snapshots."""

    def __init__(self) -> None:
        self._clients: set[WebSocket] = set()
        self._client_devices: dict[WebSocket, str] = {}
        self._lock = asyncio.Lock()

    async def add(self, ws: WebSocket) -> None:
        async with self._lock:
            self._clients.add(ws)

    async def remove(self, ws: WebSocket) -> bool:
        async with self._lock:
            self._clients.discard(ws)
            return self._client_devices.pop(ws, None) is not None

    async def set_client_device(self, ws: WebSocket, device_id: str) -> bool:
        async with self._lock:
            if ws not in self._clients:
                return False
            prev = self._client_devices.get(ws)
            if prev == device_id:
                return False
            self._client_devices[ws] = device_id
            return True

    def get_controller_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for dev_id in self._client_devices.values():
            if dev_id:
                counts[dev_id] = counts.get(dev_id, 0) + 1
        return counts

    async def broadcast(self, payload: dict[str, Any]) -> None:
        async with self._lock:
            clients = list(self._clients)
        stale: list[WebSocket] = []
        for ws in clients:
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)
        if stale:
            async with self._lock:
                for ws in stale:
                    self._clients.discard(ws)
                    self._client_devices.pop(ws, None)

    async def close_all(self, code: int = 1012, reason: str = "Server shutting down") -> None:
        async with self._lock:
            clients = list(self._clients)
            self._clients.clear()
            self._client_devices.clear()
        for ws in clients:
            try:
                await ws.close(code=code, reason=reason)
            except Exception:
                pass


class DeviceManager:
    """Coordinates discovery, pairing, persistent connections, and app inventory."""

    def __init__(self, adapter: AppleTVAdapter, repo: DatabaseRepository, ws_hub: WebSocketHub) -> None:
        self.adapter = adapter
        self.repo = repo
        self.ws_hub = ws_hub
        self._snapshots: dict[str, NowPlayingSnapshot] = {}
        self._reconnect_task: asyncio.Task[None] | None = None
        self._stopping = False

    async def start(self) -> None:
        """Connect all paired devices from DB and start background reconnect supervisor."""
        self._stopping = False
        devices = await self.repo.list_devices()
        for dev in devices:
            if dev["paired"]:
                await self.connect_device(dev["id"])
        self._reconnect_task = asyncio.create_task(self._reconnect_loop())

    async def stop(self) -> None:
        """Disconnect all active Apple TV sessions cleanly."""
        self._stopping = True
        if self._reconnect_task:
            self._reconnect_task.cancel()
            try:
                await self._reconnect_task
            except asyncio.CancelledError:
                pass
        for dev_id in list(self._snapshots.keys()):
            try:
                await self.adapter.disconnect(dev_id)
            except Exception:
                pass

    async def _reconnect_loop(self) -> None:
        while not self._stopping:
            await asyncio.sleep(15)
            try:
                devices = await self.repo.list_devices()
                for dev in devices:
                    if not dev["paired"]:
                        continue
                    snap = self._snapshots.get(dev["id"])
                    if snap is None or not snap.connected:
                        await self.connect_device(dev["id"])
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("Reconnect loop iteration failed: %s", exc)

    async def _on_device_update(self, device_id: str, snapshot: NowPlayingSnapshot) -> None:
        self._snapshots[device_id] = snapshot
        await self.ws_hub.broadcast({"type": "device_status", "status": asdict(snapshot)})

    async def scan_network(self, hosts: list[str] | None = None, timeout: int = 4) -> list[dict[str, Any]]:
        """Discover Apple TVs on LAN and sync discovery metadata into SQLite."""
        discovered = await self.adapter.scan(hosts=hosts, timeout=timeout)
        results: list[dict[str, Any]] = []
        for d in discovered:
            already_paired = bool(d.paired_protocols)
            existing = await self.repo.get_device(d.id)
            await self.repo.upsert_device(
                {
                    "id": d.id,
                    "name": existing["name"] if existing else d.name,
                    "address": d.address,
                    "model": d.model,
                    "raw_model": d.raw_model,
                    "os_name": d.os_name,
                    "os_version": d.os_version,
                    "capabilities": d.capabilities,
                    "paired": already_paired or (existing["paired"] if existing else False),
                    "paired_protocols": d.paired_protocols or (existing["paired_protocols"] if existing else []),
                }
            )
            saved = await self.repo.get_device(d.id)
            if saved:
                if saved["paired"] and (d.id not in self._snapshots or not self._snapshots[d.id].connected):
                    await self.connect_device(d.id)
                results.append(saved)
        await self.broadcast_devices_changed()
        return results

    async def connect_device(self, device_id: str) -> NowPlayingSnapshot:
        dev = await self.repo.get_device(device_id)
        if not dev:
            raise ValueError(f"Unknown device '{device_id}'.")
        try:
            snap = await self.adapter.connect(device_id, dev["address"], self._on_device_update)
            self._snapshots[device_id] = snap
            await self._on_device_update(device_id, snap)
            # Automatically refresh installed apps if device supports app_list and has none cached yet
            if "app_list" in dev["capabilities"]:
                cached_apps = await self.repo.get_device_apps(device_id)
                if not cached_apps:
                    await self.sync_device_apps(device_id)
            return snap
        except Exception as exc:
            logger.warning("Failed connecting to Apple TV %s (%s): %s", dev["name"], dev["address"], exc)
            snap = NowPlayingSnapshot(device_id=device_id, connected=False, last_error=str(exc))
            self._snapshots[device_id] = snap
            await self._on_device_update(device_id, snap)
            return snap

    async def finish_pairing(self, session_id: str, device_id: str, pin: str) -> dict[str, Any]:
        protocols = await self.adapter.finish_pairing(session_id, pin)
        await self.repo.mark_device_paired(device_id, protocols)
        await self.connect_device(device_id)
        await self.sync_device_apps(device_id)
        await self.broadcast_devices_changed()
        dev = await self.repo.get_device(device_id)
        return dev or {"id": device_id, "paired": True, "paired_protocols": protocols}

    async def sync_device_apps(self, device_id: str) -> list[dict[str, Any]]:
        """Query installed tvOS apps on device and update SQLite + auto household providers."""
        dev = await self.repo.get_device(device_id)
        if not dev:
            raise ValueError(f"Unknown device '{device_id}'.")
        if "app_list" not in dev["capabilities"]:
            return []
        snap = self._snapshots.get(device_id)
        if not snap or not snap.connected:
            snap = await self.connect_device(device_id)
            if not snap.connected:
                raise RuntimeError(snap.last_error or f"Could not connect to {dev['name']}.")
        apps = await self.adapter.list_apps(device_id)
        await self.repo.replace_device_apps(
            device_id,
            [{"bundle_id": a.bundle_id, "name": a.name} for a in apps],
        )
        await self.broadcast_devices_changed()
        return await self.repo.get_device_apps(device_id)

    async def get_all_statuses(self) -> dict[str, dict[str, Any]]:
        devices = await self.repo.list_devices()
        out: dict[str, dict[str, Any]] = {}
        for dev in devices:
            did = dev["id"]
            snap = self._snapshots.get(did)
            if snap is None:
                snap = NowPlayingSnapshot(device_id=did, connected=False)
            out[did] = asdict(snap)
        return out

    async def broadcast_devices_changed(self) -> None:
        devices = await self.repo.list_devices()
        statuses = await self.get_all_statuses()
        controller_counts = self.ws_hub.get_controller_counts()
        await self.ws_hub.broadcast(
            {
                "type": "devices_snapshot",
                "devices": devices,
                "statuses": statuses,
                "controller_counts": controller_counts,
            }
        )

    async def send_button(self, device_id: str, button: RemoteButton, action: str = "tap") -> NowPlayingSnapshot:
        await self._ensure_connected(device_id)
        await self.adapter.send_button(device_id, button, action=action)
        snap = await self.adapter.get_status(device_id)
        await self._on_device_update(device_id, snap)
        return snap

    async def send_swipe(self, device_id: str, dx: float, dy: float, duration_ms: int = 160) -> None:
        await self._ensure_connected(device_id)
        await self.adapter.send_swipe(device_id, dx, dy, duration_ms=duration_ms)

    async def set_volume(self, device_id: str, level: float) -> NowPlayingSnapshot:
        await self._ensure_connected(device_id)
        await self.adapter.set_volume(device_id, level)
        snap = await self.adapter.get_status(device_id)
        await self._on_device_update(device_id, snap)
        return snap

    async def send_text(self, device_id: str, text: str, mode: str = "set") -> NowPlayingSnapshot:
        await self._ensure_connected(device_id)
        await self.adapter.send_text(device_id, text, mode=mode)
        snap = await self.adapter.get_status(device_id)
        await self._on_device_update(device_id, snap)
        return snap

    async def launch_target(self, device_id: str, target: str) -> NowPlayingSnapshot:
        await self._ensure_connected(device_id)
        await self.adapter.launch_app(device_id, target)
        snap = await self.adapter.get_status(device_id)
        await self._on_device_update(device_id, snap)
        return snap

    async def _ensure_connected(self, device_id: str) -> None:
        snap = self._snapshots.get(device_id)
        if snap and snap.connected:
            return
        snap = await self.connect_device(device_id)
        if not snap.connected:
            raise RuntimeError(snap.last_error or f"Apple TV '{device_id}' is offline or unreachable.")
