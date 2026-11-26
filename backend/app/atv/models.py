"""Typed data models for Apple TV discovery, pairing, remote control, and live state."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Literal
from pydantic import BaseModel, Field


class RemoteButton(str, Enum):
    """Canonical remote control buttons supported across Apple TV protocols."""

    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    SELECT = "select"
    MENU = "menu"
    HOME = "home"
    HOME_HOLD = "home_hold"
    TOP_MENU = "top_menu"
    PLAY_PAUSE = "play_pause"
    PLAY = "play"
    PAUSE = "pause"
    STOP = "stop"
    NEXT = "next"
    PREVIOUS = "previous"
    SKIP_FORWARD = "skip_forward"
    SKIP_BACKWARD = "skip_backward"
    VOLUME_UP = "volume_up"
    VOLUME_DOWN = "volume_down"
    WAKEUP = "wakeup"
    SUSPEND = "suspend"
    CONTROL_CENTER = "control_center"
    SCREENSAVER = "screensaver"


@dataclass(slots=True)
class DiscoveredDevice:
    """Device discovered on the LAN via mDNS or manual IP scan."""

    id: str
    name: str
    address: str
    model: str
    raw_model: str
    os_name: str
    os_version: str
    capabilities: list[str]
    available_protocols: list[str]
    paired_protocols: list[str] = field(default_factory=list)


@dataclass(slots=True)
class InstalledApp:
    """Installed tvOS application reported by Companion protocol."""

    bundle_id: str
    name: str


@dataclass(slots=True)
class NowPlayingSnapshot:
    """Live playback & power state for a single Apple TV."""

    device_id: str
    connected: bool = False
    power_state: str = "Unknown"
    device_state: str = "Idle"
    app_name: str = ""
    app_bundle_id: str = ""
    title: str = ""
    series_name: str = ""
    season_number: int | None = None
    episode_number: int | None = None
    artist: str = ""
    album: str = ""
    position: int | None = None
    total_time: int | None = None
    volume: float | None = None
    keyboard_focused: bool = False
    keyboard_text: str = ""
    artwork_data_url: str | None = None
    last_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize snapshot cleanly into a JSON-compatible dictionary."""
        return asdict(self)


class PairingSessionInfo(BaseModel):
    """Response when initiating 4-digit PIN pairing."""

    session_id: str
    device_id: str
    device_name: str
    protocol: str
    device_provides_pin: bool = True
    step_index: int = 1
    total_steps: int = 1


class PairFinishRequest(BaseModel):
    """PIN submission for completing a pairing session."""

    session_id: str
    pin: str = Field(..., min_length=4, max_length=8)


class RemoteActionRequest(BaseModel):
    """REST payload for button presses or touchpad swipe gestures."""

    button: RemoteButton | None = None
    action: Literal["tap", "double_tap", "hold"] = "tap"
    swipe_dx: float | None = None
    swipe_dy: float | None = None
    duration_ms: int = Field(default=160, ge=40, le=1200)


class KeyboardTextRequest(BaseModel):
    """Text input sent to a focused tvOS text field."""

    text: str = Field(default="", max_length=500)
    mode: Literal["set", "append", "clear"] = "set"


class LaunchAppRequest(BaseModel):
    """Launch an installed tvOS app or URL deep link."""

    target: str = Field(..., min_length=1, max_length=1024)
