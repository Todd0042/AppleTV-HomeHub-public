"""Realistic in-memory Apple TV household simulator for E2E testing and offline UI development."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from .adapter import AppleTVAdapter, StateCallback
from .models import (
    DiscoveredDevice,
    InstalledApp,
    NowPlayingSnapshot,
    PairingSessionInfo,
    RemoteButton,
)


@dataclass
class SimulatedDeviceState:
    """Mutable internal state of a simulated Apple TV device."""

    device: DiscoveredDevice
    apps: list[InstalledApp]
    pin_code: str = "1234"
    connected: bool = False
    power_state: str = "On"
    device_state: str = "Idle"
    app_name: str = "TV"
    app_bundle_id: str = "com.apple.TVWatchList"
    title: str = ""
    series_name: str = ""
    season_number: int | None = None
    episode_number: int | None = None
    position: int = 0
    total_time: int = 0
    volume: float = 42.0
    keyboard_focused: bool = False
    keyboard_text: str = ""
    command_log: list[dict] = field(default_factory=list)
    fail_next_connect: bool = False


def _default_household_devices(start_paired: bool = False) -> dict[str, SimulatedDeviceState]:
    living_apps = [
        InstalledApp("com.netflix.Netflix", "Netflix"),
        InstalledApp("com.google.ios.youtube", "YouTube"),
        InstalledApp("com.tubi.tubitv", "Tubi"),
        InstalledApp("com.apple.TVWatchList", "Apple TV"),
        InstalledApp("com.hulu.plus", "Hulu"),
        InstalledApp("com.disney.disneyplus", "Disney+"),
        InstalledApp("com.starz.Starz", "Starz"),
        InstalledApp("com.cbs.app", "Paramount+"),
        InstalledApp("tv.pluto.ios", "Pluto TV"),
        InstalledApp("com.peacocktv.peacock", "Peacock"),
        InstalledApp("com.amazon.aiv.AIVApp", "Prime Video"),
        InstalledApp("com.spotify.client", "Spotify"),
    ]
    # Intentionally omit Starz & Peacock on Bedroom Apple TV HD to exercise missing-app preflight!
    bedroom_apps = [
        InstalledApp("com.netflix.Netflix", "Netflix"),
        InstalledApp("com.google.ios.youtube", "YouTube"),
        InstalledApp("com.tubi.tubitv", "Tubi"),
        InstalledApp("com.apple.TVWatchList", "Apple TV"),
        InstalledApp("com.hulu.plus", "Hulu"),
        InstalledApp("com.disney.disneyplus", "Disney+"),
        InstalledApp("com.amazon.aiv.AIVApp", "Prime Video"),
    ]

    living = SimulatedDeviceState(
        device=DiscoveredDevice(
            id="atv-living-4k",
            name="Living Room Apple TV 4K",
            address="192.168.1.41",
            model="Apple TV 4K (3rd gen)",
            raw_model="AppleTV14,1",
            os_name="TvOS",
            os_version="18.2",
            capabilities=["remote", "power", "volume", "app_list", "launch_app", "keyboard", "touch_swipe", "now_playing", "artwork"],
            available_protocols=["Companion", "AirPlay"],
            paired_protocols=["Companion", "AirPlay"] if start_paired else [],
        ),
        apps=living_apps,
        power_state="On",
        device_state="Playing",
        app_name="Netflix",
        app_bundle_id="com.netflix.Netflix",
        title="Stranger Things",
        series_name="Stranger Things",
        season_number=4,
        episode_number=7,
        position=840,
        total_time=3420,
        volume=46.0,
    )

    bedroom = SimulatedDeviceState(
        device=DiscoveredDevice(
            id="atv-bedroom-hd",
            name="Bedroom Apple TV HD",
            address="192.168.1.42",
            model="Apple TV HD",
            raw_model="AppleTV5,3",
            os_name="TvOS",
            os_version="18.1",
            capabilities=["remote", "power", "volume", "app_list", "launch_app", "keyboard", "touch_swipe", "now_playing", "artwork"],
            available_protocols=["Companion", "AirPlay"],
            paired_protocols=["Companion"] if start_paired else [],
        ),
        apps=bedroom_apps,
        power_state="Off",
        device_state="Idle",
        app_name="Home Screen",
        app_bundle_id="com.apple.PineBoard",
        volume=32.0,
    )

    den_gen3 = SimulatedDeviceState(
        device=DiscoveredDevice(
            id="atv-den-gen3",
            name="Den Apple TV (3rd Gen)",
            address="192.168.1.43",
            model="Apple TV (3rd generation)",
            raw_model="AppleTV3,2",
            os_name="Legacy",
            os_version="7.9",
            capabilities=["remote", "power", "volume", "legacy_dmap"],
            available_protocols=["DMAP", "AirPlay"],
            paired_protocols=["DMAP"] if start_paired else [],
        ),
        apps=[],
        power_state="On",
        device_state="Paused",
        app_name="AirPlay",
        app_bundle_id="",
        title="Home Audio Stream",
        position=120,
        total_time=240,
        volume=50.0,
    )

    return {
        living.device.id: living,
        bedroom.device.id: bedroom,
        den_gen3.device.id: den_gen3,
    }


class MockAppleTVAdapter(AppleTVAdapter):
    """Deterministic simulated Apple TV adapter for realistic E2E testing."""

    def __init__(self, start_paired: bool = False) -> None:
        self.devices: dict[str, SimulatedDeviceState] = _default_household_devices(start_paired=start_paired)
        self._callbacks: dict[str, StateCallback] = {}
        self._pairing: dict[str, tuple[str, str]] = {}

    def _snapshot_for(self, state: SimulatedDeviceState) -> NowPlayingSnapshot:
        return NowPlayingSnapshot(
            device_id=state.device.id,
            connected=state.connected,
            power_state=state.power_state,
            device_state=state.device_state,
            app_name=state.app_name,
            app_bundle_id=state.app_bundle_id,
            title=state.title,
            series_name=state.series_name,
            season_number=state.season_number,
            episode_number=state.episode_number,
            position=state.position,
            total_time=state.total_time,
            volume=state.volume,
            keyboard_focused=state.keyboard_focused,
            keyboard_text=state.keyboard_text,
        )

    async def _emit(self, device_id: str) -> None:
        state = self.devices.get(device_id)
        cb = self._callbacks.get(device_id)
        if state and cb:
            await cb(device_id, self._snapshot_for(state))

    async def scan(self, hosts: list[str] | None = None, timeout: int = 4) -> list[DiscoveredDevice]:
        if hosts:
            return [s.device for s in self.devices.values() if s.device.address in hosts]
        return [s.device for s in self.devices.values()]

    async def start_pairing(self, device_id: str, address: str | None = None) -> PairingSessionInfo:
        state = self.devices.get(device_id)
        if not state:
            raise ValueError(f"Simulated Apple TV '{device_id}' not found.")
        session_id = uuid.uuid4().hex
        protocol = state.device.available_protocols[0]
        self._pairing[session_id] = (device_id, protocol)
        return PairingSessionInfo(
            session_id=session_id,
            device_id=device_id,
            device_name=state.device.name,
            protocol=protocol,
            device_provides_pin=True,
            step_index=1,
            total_steps=1,
        )

    async def finish_pairing(self, session_id: str, pin: str) -> list[str]:
        meta = self._pairing.get(session_id)
        if not meta:
            raise ValueError("Pairing session expired or not found.")
        device_id, _ = meta
        state = self.devices[device_id]
        if pin.strip() != state.pin_code:
            raise ValueError("Invalid PIN code. Expected test PIN '1234'.")
        self._pairing.pop(session_id, None)
        state.device.paired_protocols = list(state.device.available_protocols)
        return list(state.device.paired_protocols)

    async def cancel_pairing(self, session_id: str) -> None:
        self._pairing.pop(session_id, None)

    async def connect(self, device_id: str, address: str, on_update: StateCallback) -> NowPlayingSnapshot:
        state = self.devices.get(device_id)
        if not state:
            raise ValueError(f"Simulated Apple TV '{device_id}' not found.")
        if state.fail_next_connect:
            state.fail_next_connect = False
            raise ConnectionError("Simulated transient LAN connection drop")
        state.connected = True
        self._callbacks[device_id] = on_update
        return self._snapshot_for(state)

    async def disconnect(self, device_id: str) -> None:
        state = self.devices.get(device_id)
        if state:
            state.connected = False
        self._callbacks.pop(device_id, None)

    async def get_status(self, device_id: str) -> NowPlayingSnapshot:
        state = self.devices.get(device_id)
        if not state:
            return NowPlayingSnapshot(device_id=device_id, connected=False)
        return self._snapshot_for(state)

    async def list_apps(self, device_id: str) -> list[InstalledApp]:
        state = self.devices.get(device_id)
        if not state or "app_list" not in state.device.capabilities:
            return []
        return list(state.apps)

    async def launch_app(self, device_id: str, target: str) -> None:
        state = self.devices.get(device_id)
        if not state or not state.connected:
            raise RuntimeError(f"Apple TV '{device_id}' is not connected.")
        state.command_log.append({"type": "launch_app", "target": target})
        state.power_state = "On"
        if "TVAppStore" in target or target.startswith("itms-apps://"):
            state.app_name = "App Store"
            state.app_bundle_id = "com.apple.TVAppStore"
            state.device_state = "Idle"
            state.title = "Installing Streaming App"
        elif target.startswith("youtube://"):
            state.app_name = "YouTube"
            state.app_bundle_id = "com.google.ios.youtube"
            state.device_state = "Playing"
            state.title = f"YouTube ({target.split('=')[-1]})"
            state.series_name = ""
            state.season_number = None
            state.episode_number = None
        else:
            matched = next((a for a in state.apps if a.bundle_id == target), None)
            if matched:
                state.app_name = matched.name
                state.app_bundle_id = matched.bundle_id
                state.device_state = "Idle"
            elif "://" in target:
                scheme = target.split("://", 1)[0]
                state.app_name = scheme.upper()
                state.app_bundle_id = target
                state.device_state = "Playing"
                state.title = f"Deep Link Stream ({target[:40]})"
            else:
                state.app_name = target
                state.app_bundle_id = target
        await self._emit(device_id)

    async def send_button(self, device_id: str, button: RemoteButton, action: str = "tap") -> None:
        state = self.devices.get(device_id)
        if not state or not state.connected:
            raise RuntimeError(f"Apple TV '{device_id}' is not connected.")
        state.command_log.append({"type": "button", "button": button.value, "action": action})
        if button == RemoteButton.WAKEUP:
            state.power_state = "On"
        elif button == RemoteButton.SUSPEND:
            state.power_state = "Off"
            state.device_state = "Idle"
        elif button == RemoteButton.PLAY_PAUSE:
            state.device_state = "Paused" if state.device_state == "Playing" else "Playing"
        elif button == RemoteButton.PLAY:
            state.device_state = "Playing"
        elif button == RemoteButton.PAUSE:
            state.device_state = "Paused"
        elif button == RemoteButton.VOLUME_UP:
            state.volume = min(100.0, state.volume + 4.0)
        elif button == RemoteButton.VOLUME_DOWN:
            state.volume = max(0.0, state.volume - 4.0)
        elif button == RemoteButton.HOME:
            state.app_name = "Home Screen"
            state.app_bundle_id = "com.apple.PineBoard"
            state.keyboard_focused = False
        elif button == RemoteButton.SELECT and state.app_name == "YouTube":
            state.keyboard_focused = True
        await self._emit(device_id)

    async def send_swipe(self, device_id: str, dx: float, dy: float, duration_ms: int = 160) -> None:
        state = self.devices.get(device_id)
        if not state or not state.connected:
            raise RuntimeError(f"Apple TV '{device_id}' is not connected.")
        state.command_log.append({"type": "swipe", "dx": round(dx, 3), "dy": round(dy, 3), "duration_ms": duration_ms})
        await self._emit(device_id)

    async def set_volume(self, device_id: str, level: float) -> None:
        state = self.devices.get(device_id)
        if not state or not state.connected:
            raise RuntimeError(f"Apple TV '{device_id}' is not connected.")
        state.volume = max(0.0, min(100.0, round(float(level), 1)))
        state.command_log.append({"type": "volume", "level": state.volume})
        await self._emit(device_id)

    async def send_text(self, device_id: str, text: str, mode: str = "set") -> None:
        state = self.devices.get(device_id)
        if not state or not state.connected:
            raise RuntimeError(f"Apple TV '{device_id}' is not connected.")
        if mode == "clear":
            state.keyboard_text = ""
        elif mode == "append":
            state.keyboard_text += text
        else:
            state.keyboard_text = text
        state.command_log.append({"type": "text", "mode": mode, "text": text})
        await self._emit(device_id)
