"""Abstract Apple TV communication adapter interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable, Awaitable

from .models import (
    DiscoveredDevice,
    InstalledApp,
    NowPlayingSnapshot,
    PairingSessionInfo,
    RemoteButton,
)

StateCallback = Callable[[str, NowPlayingSnapshot], Awaitable[None]]


class AppleTVAdapter(ABC):
    """Protocol adapter implemented by both RealPyATVAdapter and MockAppleTVAdapter."""

    @abstractmethod
    async def scan(self, hosts: list[str] | None = None, timeout: int = 4) -> list[DiscoveredDevice]:
        """Discover Apple TVs via mDNS or targeted IP probe."""

    @abstractmethod
    async def start_pairing(self, device_id: str, address: str | None = None) -> PairingSessionInfo:
        """Initiate pairing with the Apple TV (typically displays a 4-digit PIN on TV)."""

    @abstractmethod
    async def finish_pairing(self, session_id: str, pin: str) -> list[str]:
        """Submit PIN and return newly paired protocol names."""

    @abstractmethod
    async def cancel_pairing(self, session_id: str) -> None:
        """Abort an active pairing session."""

    @abstractmethod
    async def connect(self, device_id: str, address: str, on_update: StateCallback) -> NowPlayingSnapshot:
        """Open persistent connection and subscribe to push status updates."""

    @abstractmethod
    async def disconnect(self, device_id: str) -> None:
        """Close active connection cleanly."""

    @abstractmethod
    async def get_status(self, device_id: str) -> NowPlayingSnapshot:
        """Fetch latest device power/playback/keyboard snapshot."""

    @abstractmethod
    async def list_apps(self, device_id: str) -> list[InstalledApp]:
        """Query installed tvOS apps via Companion protocol."""

    @abstractmethod
    async def launch_app(self, device_id: str, target: str) -> None:
        """Launch app by bundle ID or open a tvOS deep-link URL."""

    @abstractmethod
    async def send_button(self, device_id: str, button: RemoteButton, action: str = "tap") -> None:
        """Send standard remote control button event."""

    @abstractmethod
    async def send_swipe(self, device_id: str, dx: float, dy: float, duration_ms: int = 160) -> None:
        """Send touchpad gesture swipe or fall back to directional step."""

    @abstractmethod
    async def set_volume(self, device_id: str, level: float) -> None:
        """Set device audio volume (0.0 to 100.0) when supported."""

    @abstractmethod
    async def send_text(self, device_id: str, text: str, mode: str = "set") -> None:
        """Set, append, or clear tvOS on-screen keyboard text."""
