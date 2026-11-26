"""Real pyatv protocol adapter for local Apple TV discovery, pairing, and control."""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyatv
from pyatv import const, interface
from pyatv.storage.file_storage import FileStorage

from .adapter import AppleTVAdapter, StateCallback
from .models import (
    DiscoveredDevice,
    InstalledApp,
    NowPlayingSnapshot,
    PairingSessionInfo,
    RemoteButton,
)

logger = logging.getLogger(__name__)


def _is_apple_tv_config(cfg: interface.BaseConfig) -> bool:
    """Filter mDNS scan results to Apple TVs (including legacy Gen 3 DMAP boxes)."""
    os_type = cfg.device_info.operating_system
    model_str = (cfg.device_info.model_str or "").lower()
    if os_type in (const.OperatingSystem.TvOS, const.OperatingSystem.Legacy):
        return True
    if "apple tv" in model_str or "appletv" in (cfg.device_info.raw_model or "").lower():
        return True
    protocols = {svc.protocol for svc in cfg.services}
    return const.Protocol.Companion in protocols or const.Protocol.DMAP in protocols


def _derive_capabilities(cfg: interface.BaseConfig) -> list[str]:
    protocols = {svc.protocol for svc in cfg.services}
    caps = ["remote", "power", "volume"]
    if const.Protocol.Companion in protocols:
        caps.extend(["app_list", "launch_app", "keyboard", "touch_swipe"])
    if const.Protocol.AirPlay in protocols or const.Protocol.MRP in protocols:
        caps.extend(["now_playing", "artwork"])
    if const.Protocol.DMAP in protocols:
        caps.append("legacy_dmap")
    return sorted(set(caps))


def _pairing_protocol_order(cfg: interface.BaseConfig) -> list[const.Protocol]:
    available = {svc.protocol for svc in cfg.services}
    order: list[const.Protocol] = []
    for proto in (const.Protocol.Companion, const.Protocol.AirPlay, const.Protocol.DMAP, const.Protocol.MRP):
        if proto in available and proto not in order:
            order.append(proto)
    return order


@dataclass
class _ActivePairing:
    session_id: str
    device_id: str
    device_name: str
    config: interface.BaseConfig
    protocol: const.Protocol
    handler: interface.PairingHandler


class _DeviceEventBridge(
    interface.PushListener,
    interface.PowerListener,
    interface.AudioListener,
    interface.KeyboardListener,
):
    """Forwards pyatv push updates into HomeHub's async snapshot pipeline."""

    def __init__(self, adapter: RealPyATVAdapter, device_id: str) -> None:
        self._adapter = adapter
        self._device_id = device_id

    def playstatus_update(self, updater: interface.PushUpdater, playstatus: interface.Playing) -> None:
        self._adapter.schedule_snapshot_refresh(self._device_id, playstatus=playstatus)

    def playstatus_error(self, updater: interface.PushUpdater, exception: Exception) -> None:
        logger.warning("PushUpdater error on %s: %s", self._device_id, exception)
        self._adapter.schedule_snapshot_refresh(self._device_id, error=str(exception))

    def powerstate_update(self, old_state: const.PowerState, new_state: const.PowerState) -> None:
        self._adapter.schedule_snapshot_refresh(self._device_id)

    def volume_update(self, old_level: float, new_level: float) -> None:
        self._adapter.schedule_snapshot_refresh(self._device_id)

    def volume_device_update(
        self,
        output_device: interface.OutputDevice,
        old_level: float,
        new_level: float,
    ) -> None:
        self._adapter.schedule_snapshot_refresh(self._device_id)

    def outputdevices_update(self, old_devices: list, new_devices: list) -> None:
        return None

    def focusstate_update(
        self, old_state: const.KeyboardFocusState, new_state: const.KeyboardFocusState
    ) -> None:
        self._adapter.schedule_snapshot_refresh(self._device_id)


class RealPyATVAdapter(AppleTVAdapter):
    """Production Apple TV protocol adapter backed by pyatv 0.18+."""

    def __init__(self, storage_path: Path) -> None:
        self.storage_path = storage_path
        self._storage: FileStorage | None = None
        self._storage_lock = asyncio.Lock()
        self._configs: dict[str, interface.BaseConfig] = {}
        self._connections: dict[str, interface.AppleTV] = {}
        self._callbacks: dict[str, StateCallback] = {}
        self._snapshots: dict[str, NowPlayingSnapshot] = {}
        self._artwork_cache: dict[str, tuple[str, str]] = {}
        self._pairing_sessions: dict[str, _ActivePairing] = {}
        self._bridges: dict[str, _DeviceEventBridge] = {}

    async def _ensure_storage(self) -> FileStorage:
        async with self._storage_lock:
            if self._storage is None:
                loop = asyncio.get_running_loop()
                self.storage_path.parent.mkdir(parents=True, exist_ok=True)
                self._storage = FileStorage(str(self.storage_path), loop)
                if self.storage_path.exists():
                    await self._storage.load()
            return self._storage

    async def _save_storage_secure(self) -> None:
        if self._storage is None:
            return
        await self._storage.save()
        if self.storage_path.exists():
            os.chmod(self.storage_path, 0o600)

    def _to_discovered(self, cfg: interface.BaseConfig) -> DiscoveredDevice:
        dev_id = cfg.identifier or (cfg.all_identifiers[0] if cfg.all_identifiers else str(cfg.address))
        paired_protocols = [
            svc.protocol.name
            for svc in cfg.services
            if getattr(svc, "credentials", None)
        ]
        return DiscoveredDevice(
            id=dev_id,
            name=cfg.name or f"Apple TV ({cfg.address})",
            address=str(cfg.address),
            model=cfg.device_info.model_str or "Apple TV",
            raw_model=cfg.device_info.raw_model or "",
            os_name=cfg.device_info.operating_system.name,
            os_version=cfg.device_info.version or "",
            capabilities=_derive_capabilities(cfg),
            available_protocols=[svc.protocol.name for svc in cfg.services],
            paired_protocols=paired_protocols,
        )

    async def _avahi_candidate_ips(self) -> list[str]:
        """Use local Avahi daemon to find Apple TV IPs when raw mDNS multicast is filtered."""
        if not shutil.which("avahi-browse"):
            return []
        candidates: list[str] = []
        seen: set[str] = set()
        for service in ("_companion-link._tcp", "_appletv-v2._tcp", "_airplay._tcp"):
            try:
                proc = await asyncio.create_subprocess_exec(
                    "avahi-browse",
                    "-r",
                    "-p",
                    "-t",
                    service,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5.0)
            except Exception:
                continue

            for line in stdout.decode("utf-8", errors="ignore").splitlines():
                if not line.startswith("="):
                    continue
                parts = line.split(";")
                if len(parts) < 9:
                    continue
                addr = parts[7].strip()
                txt = parts[9] if len(parts) > 9 else ""
                if service == "_airplay._tcp" and "appletv" not in txt.lower():
                    continue
                try:
                    ip_obj = ipaddress.ip_address(addr.split("%", 1)[0])
                    if ip_obj.version != 4:
                        continue
                except ValueError:
                    continue
                if addr not in seen:
                    seen.add(addr)
                    candidates.append(addr)
        return candidates

    async def scan(self, hosts: list[str] | None = None, timeout: int = 4) -> list[DiscoveredDevice]:
        loop = asyncio.get_running_loop()
        storage = await self._ensure_storage()
        explicit_hosts = bool(hosts)
        target_hosts = hosts if explicit_hosts else await self._avahi_candidate_ips()

        configs = await pyatv.scan(
            loop,
            hosts=target_hosts or None,
            timeout=timeout,
            storage=storage,
        )
        if not configs and target_hosts and not explicit_hosts:
            configs = await pyatv.scan(loop, timeout=timeout, storage=storage)

        found: list[DiscoveredDevice] = []
        for cfg in configs:
            if not explicit_hosts and not _is_apple_tv_config(cfg):
                continue
            dev = self._to_discovered(cfg)
            self._configs[dev.id] = cfg
            found.append(dev)
        return found

    async def _resolve_config(self, device_id: str, address: str | None = None) -> interface.BaseConfig:
        cfg = self._configs.get(device_id)
        if cfg is not None:
            return cfg
        loop = asyncio.get_running_loop()
        storage = await self._ensure_storage()
        hosts = [address] if address else await self._avahi_candidate_ips()
        configs = await pyatv.scan(
            loop,
            identifier=device_id if not hosts else None,
            hosts=hosts or None,
            timeout=4,
            storage=storage,
        )
        if not configs and address:
            avahi_hosts = await self._avahi_candidate_ips()
            if avahi_hosts:
                configs = await pyatv.scan(loop, hosts=avahi_hosts, timeout=4, storage=storage)
        for item in configs:
            item_id = item.identifier or (item.all_identifiers[0] if item.all_identifiers else str(item.address))
            self._configs[item_id] = item
            if item_id == device_id or device_id in item.all_identifiers:
                return item
        if address and configs:
            self._configs[device_id] = configs[0]
            return configs[0]
        raise ValueError(f"Apple TV '{device_id}' could not be located on the LAN.")

    async def start_pairing(self, device_id: str, address: str | None = None) -> PairingSessionInfo:
        cfg = await self._resolve_config(device_id, address)
        order = _pairing_protocol_order(cfg)
        if not order:
            raise RuntimeError(f"No pairable protocols found for {cfg.name}.")

        # Prefer pairing the first unpaired primary protocol (Companion -> AirPlay -> DMAP)
        chosen = order[0]
        for proto in order:
            svc = cfg.get_service(proto)
            if svc and not getattr(svc, "credentials", None):
                chosen = proto
                break

        loop = asyncio.get_running_loop()
        storage = await self._ensure_storage()
        handler = await pyatv.pair(cfg, chosen, loop, storage=storage, name="AppleTV-HomeHub")
        await handler.begin()

        session_id = uuid.uuid4().hex
        self._pairing_sessions[session_id] = _ActivePairing(
            session_id=session_id,
            device_id=device_id,
            device_name=cfg.name,
            config=cfg,
            protocol=chosen,
            handler=handler,
        )
        return PairingSessionInfo(
            session_id=session_id,
            device_id=device_id,
            device_name=cfg.name,
            protocol=chosen.name,
            device_provides_pin=handler.device_provides_pin,
            step_index=1,
            total_steps=1,
        )

    async def finish_pairing(self, session_id: str, pin: str) -> list[str]:
        session = self._pairing_sessions.get(session_id)
        if not session:
            raise ValueError("Pairing session expired or not found.")
        try:
            session.handler.pin(pin.strip())
            await session.handler.finish()
            if not session.handler.has_paired:
                raise RuntimeError("Pairing did not succeed; verify the 4-digit PIN on the TV.")
            await self._save_storage_secure()
            self._configs[session.device_id] = session.config
            return [
                svc.protocol.name
                for svc in session.config.services
                if getattr(svc, "credentials", None)
            ]
        finally:
            await session.handler.close()
            self._pairing_sessions.pop(session_id, None)

    async def cancel_pairing(self, session_id: str) -> None:
        session = self._pairing_sessions.pop(session_id, None)
        if session:
            await session.handler.close()

    async def connect(self, device_id: str, address: str, on_update: StateCallback) -> NowPlayingSnapshot:
        if device_id in self._connections:
            await self.disconnect(device_id)

        cfg = await self._resolve_config(device_id, address)
        loop = asyncio.get_running_loop()
        storage = await self._ensure_storage()
        atv = await pyatv.connect(cfg, loop, storage=storage)

        bridge = _DeviceEventBridge(self, device_id)
        self._connections[device_id] = atv
        self._callbacks[device_id] = on_update
        self._bridges[device_id] = bridge

        atv.push_updater.listener = bridge
        atv.power.listener = bridge
        atv.audio.listener = bridge
        atv.keyboard.listener = bridge
        try:
            atv.push_updater.start()
        except Exception as exc:
            logger.debug("PushUpdater start skipped for %s: %s", device_id, exc)

        snap = await self._build_snapshot(device_id, atv)
        self._snapshots[device_id] = snap
        return snap

    async def disconnect(self, device_id: str) -> None:
        atv = self._connections.pop(device_id, None)
        self._bridges.pop(device_id, None)
        if atv:
            try:
                atv.push_updater.stop()
            except Exception:
                pass
            atv.close()
        snap = self._snapshots.get(device_id) or NowPlayingSnapshot(device_id=device_id)
        snap.connected = False
        self._snapshots[device_id] = snap

    def schedule_snapshot_refresh(
        self,
        device_id: str,
        playstatus: interface.Playing | None = None,
        error: str = "",
    ) -> None:
        asyncio.create_task(self._refresh_and_emit(device_id, playstatus=playstatus, error=error))

    async def _refresh_and_emit(
        self,
        device_id: str,
        playstatus: interface.Playing | None = None,
        error: str = "",
    ) -> None:
        atv = self._connections.get(device_id)
        if not atv:
            return
        snap = await self._build_snapshot(device_id, atv, playstatus=playstatus, error=error)
        self._snapshots[device_id] = snap
        cb = self._callbacks.get(device_id)
        if cb:
            await cb(device_id, snap)

    async def _build_snapshot(
        self,
        device_id: str,
        atv: interface.AppleTV,
        playstatus: interface.Playing | None = None,
        error: str = "",
    ) -> NowPlayingSnapshot:
        snap = NowPlayingSnapshot(device_id=device_id, connected=True, last_error=error)

        if atv.features.in_state(const.FeatureState.Available, const.FeatureName.PowerState):
            try:
                snap.power_state = atv.power.power_state.name
            except Exception:
                pass

        if atv.features.in_state(const.FeatureState.Available, const.FeatureName.Volume):
            try:
                snap.volume = round(float(atv.audio.volume), 1)
            except Exception:
                pass

        if atv.features.in_state(const.FeatureState.Available, const.FeatureName.TextFocusState):
            try:
                snap.keyboard_focused = (
                    atv.keyboard.text_focus_state == const.KeyboardFocusState.Focused
                )
            except Exception:
                pass

        if atv.features.in_state(const.FeatureState.Available, const.FeatureName.App):
            try:
                app = atv.metadata.app
                if app:
                    snap.app_name = app.name or ""
                    snap.app_bundle_id = app.identifier or ""
            except Exception:
                pass

        playing = playstatus
        if playing is None:
            try:
                playing = await atv.metadata.playing()
            except Exception:
                playing = None

        if playing is not None:
            snap.device_state = playing.device_state.name
            snap.title = playing.title or ""
            snap.series_name = playing.series_name or ""
            snap.season_number = playing.season_number
            snap.episode_number = playing.episode_number
            snap.artist = playing.artist or ""
            snap.album = playing.album or ""
            snap.position = playing.position
            snap.total_time = playing.total_time

        if atv.features.in_state(const.FeatureState.Available, const.FeatureName.Artwork):
            try:
                art_id = atv.metadata.artwork_id or ""
                cached = self._artwork_cache.get(device_id)
                if art_id and cached and cached[0] == art_id:
                    snap.artwork_data_url = cached[1]
                elif snap.title or snap.series_name:
                    art = await atv.metadata.artwork(width=320)
                    if art and art.bytes:
                        b64 = base64.b64encode(art.bytes).decode("ascii")
                        data_url = f"data:{art.mimetype};base64,{b64}"
                        self._artwork_cache[device_id] = (art_id, data_url)
                        snap.artwork_data_url = data_url
            except Exception:
                pass

        return snap

    def _require_conn(self, device_id: str) -> interface.AppleTV:
        atv = self._connections.get(device_id)
        if not atv:
            raise RuntimeError(f"Apple TV '{device_id}' is not connected.")
        return atv

    async def get_status(self, device_id: str) -> NowPlayingSnapshot:
        atv = self._connections.get(device_id)
        if not atv:
            return self._snapshots.get(device_id, NowPlayingSnapshot(device_id=device_id, connected=False))
        snap = await self._build_snapshot(device_id, atv)
        self._snapshots[device_id] = snap
        return snap

    async def list_apps(self, device_id: str) -> list[InstalledApp]:
        atv = self._require_conn(device_id)
        if not atv.features.in_state(const.FeatureState.Available, const.FeatureName.AppList):
            return []
        apps = await atv.apps.app_list()
        return [InstalledApp(bundle_id=a.identifier, name=a.name) for a in apps if a.identifier]

    async def launch_app(self, device_id: str, target: str) -> None:
        atv = self._require_conn(device_id)
        await atv.apps.launch_app(target)
        await self._refresh_and_emit(device_id)

    async def send_button(self, device_id: str, button: RemoteButton, action: str = "tap") -> None:
        atv = self._require_conn(device_id)
        rc = atv.remote_control

        if button == RemoteButton.WAKEUP:
            if atv.features.in_state(const.FeatureState.Available, const.FeatureName.TurnOn):
                await atv.power.turn_on()
            else:
                await rc.wakeup()
            await self._refresh_and_emit(device_id)
            return

        if button == RemoteButton.SUSPEND:
            if atv.features.in_state(const.FeatureState.Available, const.FeatureName.TurnOff):
                await atv.power.turn_off()
            else:
                await rc.suspend()
            await self._refresh_and_emit(device_id)
            return

        if button == RemoteButton.VOLUME_UP:
            await atv.audio.volume_up()
            await self._refresh_and_emit(device_id)
            return

        if button == RemoteButton.VOLUME_DOWN:
            await atv.audio.volume_down()
            await self._refresh_and_emit(device_id)
            return

        action_map = {
            "tap": const.InputAction.SingleTap,
            "double_tap": const.InputAction.DoubleTap,
            "hold": const.InputAction.Hold,
        }
        input_action = action_map.get(action, const.InputAction.SingleTap)

        if button in {
            RemoteButton.UP,
            RemoteButton.DOWN,
            RemoteButton.LEFT,
            RemoteButton.RIGHT,
            RemoteButton.SELECT,
            RemoteButton.MENU,
            RemoteButton.HOME,
            RemoteButton.PLAY_PAUSE,
        }:
            method = getattr(rc, button.value)
            await method(action=input_action)
        else:
            method = getattr(rc, button.value)
            await method()

    async def send_swipe(self, device_id: str, dx: float, dy: float, duration_ms: int = 160) -> None:
        atv = self._require_conn(device_id)
        if atv.features.in_state(const.FeatureState.Available, const.FeatureName.Swipe):
            # pyatv TouchGestures uses normalized 0..1000 surface coordinates
            start_x, start_y = 500, 500
            end_x = max(50, min(950, int(start_x + dx * 350)))
            end_y = max(50, min(950, int(start_y + dy * 350)))
            await atv.touch.swipe(start_x, start_y, end_x, end_y, duration_ms)
            return

        # Clean fallback to D-pad step on devices/protocols lacking touch gestures
        if abs(dx) >= abs(dy):
            await self.send_button(device_id, RemoteButton.RIGHT if dx > 0 else RemoteButton.LEFT)
        else:
            await self.send_button(device_id, RemoteButton.DOWN if dy > 0 else RemoteButton.UP)

    async def set_volume(self, device_id: str, level: float) -> None:
        atv = self._require_conn(device_id)
        clamped = max(0.0, min(100.0, float(level)))
        await atv.audio.set_volume(clamped)
        await self._refresh_and_emit(device_id)

    async def send_text(self, device_id: str, text: str, mode: str = "set") -> None:
        atv = self._require_conn(device_id)
        if mode == "clear":
            await atv.keyboard.text_clear()
        elif mode == "append":
            await atv.keyboard.text_append(text)
        else:
            await atv.keyboard.text_set(text)
        await self._refresh_and_emit(device_id)
