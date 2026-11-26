import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  CornerDownLeft,
  Home,
  Keyboard,
  MousePointerClick,
  Pause,
  Play,
  Power,
  RotateCcw,
  RotateCw,
  Send,
  Sparkles,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client";
import { useKeyboardRemote } from "../hooks/useKeyboardRemote";
import { useTouchpad } from "../hooks/useTouchpad";
import type { AppleTVDevice, DeviceStatus, InstalledApp } from "../types";

interface RemotePanelProps {
  device: AppleTVDevice | undefined;
  status: DeviceStatus | undefined;
  apps: InstalledApp[];
  sendWsSwipe: (deviceId: string, dx: number, dy: number) => boolean;
  onStatusUpdate: (status: DeviceStatus) => void;
  onNotify: (kind: "success" | "info" | "error", title: string, detail?: string) => void;
  prefillKeyboardText?: string;
  onClearPrefill?: () => void;
  onGoToSetup: () => void;
  isMobileView?: boolean;
}

const EXTRA_VIDEO_STREAMING_BUNDLES = new Set([
  "com.wbd.stream",
  "com.hbo.hbonow",
  "com.dishdigital.sling",
  "tv.twitch",
  "com.uie.foxsports",
  "com.fxnetworks.ios.fxnow",
  "com.aetn.history.ios.watch",
  "com.espn.scorecenter",
  "com.crunchyroll.crunchyroll",
  "com.plexapp.plex",
  "com.firecore.infuse",
  "com.discovery.discoveryplus",
  "com.amcplus.amcplus",
  "com.roku.ios.therokuchannel",
  "com.fandangonow.fandangonow",
  "com.pbs.video",
  "com.google.ios.youtubeunplugged",
]);

function filterVideoStreamingApps(apps: InstalledApp[]): InstalledApp[] {
  const hasAppleTvWatchList = apps.some((a) => a.bundle_id === "com.apple.TVWatchList");
  return apps.filter((app) => {
    const bid = app.bundle_id.toLowerCase();
    if (hasAppleTvWatchList && (bid === "com.apple.tvmovies" || bid === "com.apple.tvshows")) {
      return false;
    }
    return app.provider_id !== null || EXTRA_VIDEO_STREAMING_BUNDLES.has(bid);
  });
}

export function RemotePanel({
  device,
  status,
  apps,
  sendWsSwipe,
  onStatusUpdate,
  onNotify,
  prefillKeyboardText,
  onClearPrefill,
  onGoToSetup,
  isMobileView = false,
}: RemotePanelProps) {
  const [padMode, setPadMode] = useState<"touchpad" | "dpad">("dpad");
  const [hotkeysEnabled, setHotkeysEnabled] = useState(false);
  const [textInput, setTextInput] = useState("");
  const [busyButton, setBusyButton] = useState<string | null>(null);

  useEffect(() => {
    if (prefillKeyboardText) {
      setTextInput(prefillKeyboardText);
      onClearPrefill?.();
    }
  }, [onClearPrefill, prefillKeyboardText]);

  const sendButton = useCallback(
    async (button: string, action: "tap" | "double_tap" | "hold" = "tap") => {
      if (!device) return;
      setBusyButton(button);
      try {
        const res = await api.sendButton(device.id, button, action);
        if (res.status) onStatusUpdate(res.status);
      } catch (err) {
        onNotify("error", "Remote command failed", err instanceof Error ? err.message : String(err));
      } finally {
        setBusyButton(null);
      }
    },
    [device, onNotify, onStatusUpdate]
  );

  const sendSwipe = useCallback(
    (dx: number, dy: number) => {
      if (!device) return;
      const sentWs = sendWsSwipe(device.id, dx, dy);
      if (!sentWs) {
        api.sendSwipe(device.id, dx, dy).catch(() => undefined);
      }
    },
    [device, sendWsSwipe]
  );

  useKeyboardRemote({
    enabled: hotkeysEnabled && Boolean(device?.paired),
    onButton: (btn) => {
      void sendButton(btn);
    },
  });

  const touchpad = useTouchpad({
    enabled: padMode === "touchpad" && Boolean(device?.paired),
    onSwipe: sendSwipe,
    onTapSelect: () => {
      void sendButton("select");
    },
  });

  const handleSendText = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!device || !textInput.trim()) return;
    try {
      const res = await api.sendText(device.id, textInput, "set");
      if (res.status) onStatusUpdate(res.status);
      onNotify("success", `Sent text to ${device.name}`);
    } catch (err) {
      onNotify("error", "Keyboard send failed", err instanceof Error ? err.message : String(err));
    }
  };

  const handleClearText = async () => {
    if (!device) return;
    setTextInput("");
    try {
      const res = await api.sendText(device.id, "", "clear");
      if (res.status) onStatusUpdate(res.status);
    } catch {
      // ignore if keyboard unavailable
    }
  };

  const handleLaunchApp = async (bundleId: string, name: string) => {
    if (!device) return;
    try {
      const res = await api.launchTargetDirect(device.id, bundleId);
      if (res.status) onStatusUpdate(res.status);
      onNotify("info", `Opened ${name} on ${device.name}`);
    } catch (err) {
      onNotify("error", `Failed opening ${name}`, err instanceof Error ? err.message : String(err));
    }
  };

  if (!device) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-6 text-center">
        <div className="rounded-2xl border border-white/10 bg-white/5 p-6 max-w-xs">
          <p className="text-sm font-semibold text-white">No Apple TV Selected</p>
          <p className="mt-1.5 text-xs text-zinc-400">
            Scan your local network in Setup to discover and pair your household Apple TVs.
          </p>
          <button
            type="button"
            onClick={onGoToSetup}
            className="mt-4 w-full rounded-xl bg-cyan-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-cyan-400 transition-colors cursor-pointer"
          >
            Go to Setup Wizard
          </button>
        </div>
      </div>
    );
  }

  if (!device.paired) {
    return (
      <div className="flex h-full flex-col items-center justify-center p-6 text-center">
        <div className="rounded-2xl border border-amber-400/25 bg-amber-500/10 p-6 max-w-xs">
          <p className="text-sm font-semibold text-amber-100">{device.name}</p>
          <p className="mt-1.5 text-xs text-amber-200/80">
            Discovered at {device.address}, waiting for 4-digit PIN pairing before remote control is enabled.
          </p>
          <button
            type="button"
            onClick={onGoToSetup}
            className="mt-4 w-full rounded-xl bg-amber-400 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-amber-300 transition-colors cursor-pointer"
          >
            Pair in Setup
          </button>
        </div>
      </div>
    );
  }

  const isOff = status?.power_state === "Off";
  const isPlaying = status?.device_state === "Playing";
  const supportsApps = device.capabilities.includes("app_list");
  const streamingApps = filterVideoStreamingApps(apps);

  return (
    <div className={`flex flex-col gap-3.5 ${isMobileView ? "pb-24" : "h-full overflow-y-auto p-4"}`}>
      {/* Device Status Card */}
      <div className="rounded-2xl border border-white/10 bg-[#121723]/95 p-3.5">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span
                className={`h-2 w-2 rounded-full ${
                  !status?.connected
                    ? "bg-rose-500"
                    : isOff
                    ? "bg-amber-400"
                    : isPlaying
                    ? "bg-emerald-400"
                    : "bg-cyan-400"
                }`}
              />
              <span className="truncate text-sm font-semibold text-white">{device.name}</span>
            </div>
            <div className="mt-0.5 truncate text-[11px] text-zinc-400">
              {status?.connected
                ? isOff
                  ? "Standby"
                  : status.app_name || "Connected"
                : "Offline / Reconnecting"}
              {status?.title ? ` · ${status.title}` : ""}
            </div>
          </div>

          <button
            type="button"
            onClick={() => void sendButton(isOff ? "wakeup" : "suspend")}
            title={isOff ? "Wake Apple TV" : "Sleep Apple TV"}
            aria-label={isOff ? "Wake Apple TV" : "Sleep Apple TV"}
            className={`rounded-xl border px-2.5 py-2 transition-colors cursor-pointer ${
              isOff
                ? "border-amber-400/40 bg-amber-500/20 text-amber-200 hover:bg-amber-500/30"
                : "border-white/10 bg-white/5 text-zinc-300 hover:bg-rose-500/20 hover:text-rose-200"
            }`}
          >
            <Power className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Mode Switcher: Buttons (default) vs Touchpad */}
      <div className="flex items-center justify-between gap-2">
        <div className="grid flex-1 grid-cols-2 rounded-xl border border-white/10 bg-black/30 p-1">
          <button
            type="button"
            onClick={() => setPadMode("dpad")}
            className={`rounded-lg py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
              padMode === "dpad" ? "bg-cyan-500/25 text-cyan-100" : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Buttons
          </button>
          <button
            type="button"
            onClick={() => setPadMode("touchpad")}
            className={`rounded-lg py-1.5 text-xs font-semibold transition-colors cursor-pointer ${
              padMode === "touchpad" ? "bg-cyan-500/25 text-cyan-100" : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Touchpad
          </button>
        </div>

        {!isMobileView && (
          <button
            type="button"
            onClick={() => setHotkeysEnabled((v) => !v)}
            title="Toggle desktop keyboard arrow/Enter/Esc shortcuts"
            className={`rounded-xl border px-2.5 py-1.5 text-[11px] font-semibold transition-colors cursor-pointer ${
              hotkeysEnabled
                ? "border-cyan-400/50 bg-cyan-500/20 text-cyan-200"
                : "border-white/10 bg-white/5 text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Keys {hotkeysEnabled ? "ON" : "OFF"}
          </button>
        )}
      </div>

      {/* Interactive Touchpad OR Classic D-Pad */}
      {padMode === "touchpad" ? (
        <div className="relative">
          <div
            ref={touchpad.surfaceRef}
            {...touchpad.handlers}
            data-testid="remote-touchpad-surface"
            className={`touchpad-surface relative flex h-44 select-none flex-col items-center justify-center rounded-3xl p-4 text-center transition-all cursor-pointer ${
              touchpad.pointerLocked ? "ring-2 ring-cyan-400" : ""
            }`}
          >
            <div className="grid grid-cols-3 gap-3 opacity-35 pointer-events-none">
              <div />
              <ChevronUp className="h-4 w-4 text-cyan-200" />
              <div />
              <ChevronLeft className="h-4 w-4 text-cyan-200" />
              <div className="h-4 w-4 rounded-full border border-cyan-300/60" />
              <ChevronRight className="h-4 w-4 text-cyan-200" />
              <div />
              <ChevronDown className="h-4 w-4 text-cyan-200" />
              <div />
            </div>
            <div className="mt-3 text-xs font-medium text-zinc-300">
              {touchpad.pointerLocked
                ? "Clickpad Active — Glide 1 Finger · Click = Select · Esc = Exit"
                : touchpad.gestureDirection
                ? `Gesture: ${touchpad.gestureDirection.toUpperCase()}`
                : touchpad.hasTouchpadOrTouch
                ? "Swipe or 2-finger scroll · Click for Clickpad / Select"
                : "Click to Select · Switch to Buttons for D-pad"}
            </div>
          </div>

          {/* Discreet corner micro-buttons for quick single clicks without leaving touchpad */}
          <div className="mt-2 grid grid-cols-5 gap-1.5">
            {(
              [
                ["left", ChevronLeft, "Left"],
                ["up", ChevronUp, "Up"],
                ["select", CornerDownLeft, "Select"],
                ["down", ChevronDown, "Down"],
                ["right", ChevronRight, "Right"],
              ] as const
            ).map(([btn, Icon, label]) => (
              <button
                key={btn}
                type="button"
                aria-label={label}
                onClick={() => void sendButton(btn)}
                className="flex items-center justify-center rounded-xl border border-white/10 bg-white/5 py-2 text-zinc-200 hover:bg-white/12 active:scale-95 transition-all cursor-pointer"
              >
                <Icon className="h-4 w-4" />
              </button>
            ))}
          </div>

          {touchpad.hasTouchpadOrTouch && !isMobileView && (
            <button
              type="button"
              onClick={touchpad.toggleClickpadLock}
              className="mt-2 flex w-full items-center justify-center gap-1.5 rounded-xl border border-white/10 bg-white/5 py-1.5 text-[11px] font-medium text-zinc-300 hover:bg-white/10 cursor-pointer"
            >
              <MousePointerClick className="h-3.5 w-3.5 text-cyan-300" />
              <span>{touchpad.pointerLocked ? "Exit Laptop Clickpad (Esc)" : "Lock Laptop Clickpad"}</span>
            </button>
          )}
        </div>
      ) : (
        <div
          data-testid="remote-button-pad"
          className="flex flex-col items-center justify-center rounded-3xl border border-white/10 bg-[#111622] p-4"
        >
          <div className="grid w-full max-w-[280px] grid-cols-3 gap-3">
            <div />
            <button
              type="button"
              aria-label="Up"
              onClick={() => void sendButton("up")}
              className="flex h-16 w-full items-center justify-center rounded-2xl border border-white/15 bg-white/8 hover:bg-white/15 active:scale-95 text-white transition-all cursor-pointer"
            >
              <ChevronUp className="h-7 w-7" />
            </button>
            <div />
            <button
              type="button"
              aria-label="Left"
              onClick={() => void sendButton("left")}
              className="flex h-16 w-full items-center justify-center rounded-2xl border border-white/15 bg-white/8 hover:bg-white/15 active:scale-95 text-white transition-all cursor-pointer"
            >
              <ChevronLeft className="h-7 w-7" />
            </button>
            <button
              type="button"
              aria-label="Select"
              onClick={() => void sendButton("select")}
              className="flex h-16 w-full items-center justify-center rounded-2xl bg-cyan-500 text-base font-extrabold tracking-wide text-slate-950 shadow-lg shadow-cyan-500/25 hover:bg-cyan-400 active:scale-95 transition-all cursor-pointer"
            >
              OK
            </button>
            <button
              type="button"
              aria-label="Right"
              onClick={() => void sendButton("right")}
              className="flex h-16 w-full items-center justify-center rounded-2xl border border-white/15 bg-white/8 hover:bg-white/15 active:scale-95 text-white transition-all cursor-pointer"
            >
              <ChevronRight className="h-7 w-7" />
            </button>
            <div />
            <button
              type="button"
              aria-label="Down"
              onClick={() => void sendButton("down")}
              className="flex h-16 w-full items-center justify-center rounded-2xl border border-white/15 bg-white/8 hover:bg-white/15 active:scale-95 text-white transition-all cursor-pointer"
            >
              <ChevronDown className="h-7 w-7" />
            </button>
            <div />
          </div>
        </div>
      )}

      {/* Primary System & Transport Controls */}
      <div className="grid grid-cols-3 gap-2.5">
        <button
          type="button"
          onClick={() => void sendButton("menu")}
          className="flex h-12 items-center justify-center gap-1.5 rounded-xl border border-white/12 bg-white/8 text-sm font-semibold text-zinc-100 hover:bg-white/14 active:scale-95 transition-all cursor-pointer"
        >
          <span>Back</span>
        </button>
        <button
          type="button"
          onClick={() => void sendButton("play_pause")}
          aria-label="Play or Pause"
          className="flex h-12 items-center justify-center gap-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/20 text-sm font-semibold text-cyan-100 hover:bg-cyan-500/30 active:scale-95 transition-all cursor-pointer"
        >
          {isPlaying ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
          <span>{isPlaying ? "Pause" : "Play"}</span>
        </button>
        <button
          type="button"
          onClick={() => void sendButton("home")}
          onDoubleClick={() => void sendButton("home_hold")}
          className="flex h-12 items-center justify-center gap-1.5 rounded-xl border border-white/12 bg-white/8 text-sm font-semibold text-zinc-100 hover:bg-white/14 active:scale-95 transition-all cursor-pointer"
        >
          <Home className="h-4 w-4" />
          <span>Home</span>
        </button>
      </div>

      {/* Seek & Volume Controls (simple standard TV/AppleTV volume up/down) */}
      <div className="grid grid-cols-4 gap-2">
        <button
          type="button"
          aria-label="Skip Backward"
          onClick={() => void sendButton("skip_backward")}
          className="flex h-11 items-center justify-center gap-1 rounded-xl border border-white/12 bg-white/6 text-xs font-semibold text-zinc-200 hover:bg-white/12 active:scale-95 transition-all cursor-pointer"
        >
          <RotateCcw className="h-4 w-4" />
          <span>10s</span>
        </button>
        <button
          type="button"
          aria-label="Skip Forward"
          onClick={() => void sendButton("skip_forward")}
          className="flex h-11 items-center justify-center gap-1 rounded-xl border border-white/12 bg-white/6 text-xs font-semibold text-zinc-200 hover:bg-white/12 active:scale-95 transition-all cursor-pointer"
        >
          <RotateCw className="h-4 w-4" />
          <span>10s</span>
        </button>
        <button
          type="button"
          aria-label="Volume Down"
          disabled={busyButton === "volume_down"}
          onClick={() => void sendButton("volume_down")}
          className="flex h-11 items-center justify-center gap-1 rounded-xl border border-white/12 bg-white/6 text-xs font-semibold text-zinc-100 hover:bg-white/12 active:scale-95 transition-all cursor-pointer"
        >
          <VolumeX className="h-4 w-4" />
          <span>Vol-</span>
        </button>
        <button
          type="button"
          aria-label="Volume Up"
          disabled={busyButton === "volume_up"}
          onClick={() => void sendButton("volume_up")}
          className="flex h-11 items-center justify-center gap-1 rounded-xl border border-white/12 bg-white/6 text-xs font-semibold text-zinc-100 hover:bg-white/12 active:scale-95 transition-all cursor-pointer"
        >
          <Volume2 className="h-4 w-4" />
          <span>Vol+</span>
        </button>
      </div>

      {status?.volume !== null && status?.volume !== undefined && (
        <div className="flex items-center gap-2 px-1 text-[11px] text-zinc-400">
          <Volume2 className="h-3.5 w-3.5 text-zinc-400" />
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/10">
            <div
              className="h-full rounded-full bg-cyan-400 transition-all"
              style={{ width: `${Math.min(100, Math.max(0, status.volume))}%` }}
            />
          </div>
          <span className="tabular-nums text-zinc-300">{Math.round(status.volume)}%</span>
        </div>
      )}

      {/* Keyboard Text Input Bridge */}
      <form
        onSubmit={handleSendText}
        className={`rounded-2xl border p-2.5 transition-colors ${
          status?.keyboard_focused
            ? "border-cyan-400/60 bg-cyan-500/10"
            : "border-white/10 bg-white/[0.03]"
        }`}
      >
        <div className="mb-1.5 flex items-center justify-between text-[11px] font-medium text-zinc-400">
          <span className="flex items-center gap-1.5">
            <Keyboard className="h-3.5 w-3.5 text-cyan-300" />
            <span>TV Keyboard Bridge</span>
          </span>
          {status?.keyboard_focused && (
            <span className="inline-flex items-center gap-1 rounded-full bg-cyan-500/20 px-2 py-0.5 text-[10px] font-semibold text-cyan-200">
              <Sparkles className="h-2.5 w-2.5" /> Field Active
            </span>
          )}
        </div>
        <div className="flex gap-1.5">
          <input
            type="text"
            value={textInput}
            onChange={(e) => setTextInput(e.target.value)}
            placeholder="Type text to Apple TV…"
            className="min-w-0 flex-1 rounded-xl border border-white/12 bg-black/40 px-2.5 py-1.5 text-xs text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
          />
          <button
            type="submit"
            aria-label="Send text to Apple TV"
            className="rounded-xl bg-cyan-500 px-2.5 py-1.5 text-xs font-bold text-slate-950 hover:bg-cyan-400 cursor-pointer"
          >
            <Send className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={handleClearText}
            className="rounded-xl border border-white/10 bg-white/5 px-2 py-1.5 text-[11px] text-zinc-300 hover:bg-white/10 cursor-pointer"
          >
            Clear
          </button>
        </div>
      </form>

      {/* Video Streaming Apps Quick Launcher */}
      {supportsApps && streamingApps.length > 0 && (
        <div className="rounded-2xl border border-white/10 bg-white/[0.03] p-3">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
              Streaming Apps ({streamingApps.length})
            </span>
          </div>
          <div className="grid grid-cols-3 gap-1.5">
            {streamingApps.map((app) => (
              <button
                key={app.bundle_id}
                type="button"
                onClick={() => void handleLaunchApp(app.bundle_id, app.app_name)}
                className="truncate rounded-xl border border-white/8 bg-white/5 px-2 py-1.5 text-[11px] font-medium text-zinc-200 hover:border-cyan-400/40 hover:bg-cyan-500/15 hover:text-white transition-colors cursor-pointer"
                title={app.app_name}
              >
                {app.bundle_id === "com.apple.TVWatchList" ? "Apple TV" : app.app_name}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
