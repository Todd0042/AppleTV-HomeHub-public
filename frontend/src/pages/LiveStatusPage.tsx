import { Activity, Pause, Play, Power, RefreshCw, Tv, Volume2 } from "lucide-react";
import { api } from "../api/client";
import { statusDotColor } from "../components/TopBar";
import type { AppleTVDevice, DeviceStatus } from "../types";

interface LiveStatusPageProps {
  devices: AppleTVDevice[];
  statuses: Record<string, DeviceStatus>;
  controllerCounts?: Record<string, number>;
  activeDeviceId: string | null;
  onSelectDevice: (deviceId: string) => void;
  onStatusUpdate: (status: DeviceStatus) => void;
  onGoToSetup: () => void;
}

function formatDuration(seconds: number | null): string {
  if (seconds === null || seconds === undefined) return "0:00";
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

export function LiveStatusPage({
  devices,
  statuses,
  controllerCounts = {},
  activeDeviceId,
  onSelectDevice,
  onStatusUpdate,
  onGoToSetup,
}: LiveStatusPageProps) {
  const sendQuickButton = async (deviceId: string, button: string) => {
    const res = await api.sendButton(deviceId, button);
    if (res.status) onStatusUpdate(res.status);
  };

  const handleReconnect = async (deviceId: string) => {
    const res = await api.reconnectDevice(deviceId);
    if (res.status) onStatusUpdate(res.status);
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-cyan-300 text-xs font-semibold uppercase tracking-wider">
            <Activity className="h-4 w-4" />
            <span>Whole-House Overview</span>
          </div>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-white">Live Apple TV Status</h1>
          <p className="mt-0.5 text-xs text-zinc-400">
            Real-time power state, active apps, and playback progress across every Apple TV on your LAN—each phone or
            browser independently controls whichever room it selects.
          </p>
        </div>

        <button
          type="button"
          onClick={onGoToSetup}
          className="rounded-xl border border-white/12 bg-white/5 px-3.5 py-2 text-xs font-semibold text-zinc-200 hover:bg-white/10 cursor-pointer"
        >
          Manage Devices
        </button>
      </div>

      {devices.length === 0 ? (
        <div className="glass-panel rounded-3xl p-8 text-center">
          <Tv className="mx-auto h-9 w-9 text-cyan-300/75" />
          <p className="mt-3 text-sm font-semibold text-white">No Apple TVs Discovered Yet</p>
          <p className="mt-1 text-xs text-zinc-400">
            Run a quick local network scan in Setup to find and pair every Apple TV in your house.
          </p>
          <button
            type="button"
            onClick={onGoToSetup}
            className="mt-4 rounded-xl bg-cyan-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-cyan-400 cursor-pointer"
          >
            Open Setup Wizard
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          {devices.map((dev) => {
            const st = statuses[dev.id];
            const isSelected = dev.id === activeDeviceId;
            const isOff = st?.power_state === "Off";
            const isPlaying = st?.device_state === "Playing";
            const progressPct =
              st?.total_time && st.total_time > 0 && st.position !== null
                ? Math.min(100, Math.round((st.position / st.total_time) * 100))
                : null;

            return (
              <div
                key={dev.id}
                className={`glass-panel flex flex-col justify-between gap-4 rounded-3xl p-5 transition-all ${
                  isSelected ? "ring-2 ring-cyan-400/50" : ""
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl border border-white/10 bg-white/5">
                      <Tv className="h-5 w-5 text-cyan-300" />
                    </div>
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          className="h-2.5 w-2.5 rounded-full"
                          style={{ backgroundColor: statusDotColor(dev, st) }}
                        />
                        <h2 className="truncate text-base font-bold text-white">{dev.name}</h2>
                        {isSelected && (
                          <span className="rounded-md bg-cyan-500/20 px-2 py-0.5 text-[10px] font-bold uppercase text-cyan-200">
                            Active
                          </span>
                        )}
                        {(controllerCounts[dev.id] ?? 0) > 0 && (
                          <span className="rounded-md border border-indigo-400/35 bg-indigo-500/20 px-2 py-0.5 text-[10px] font-semibold text-indigo-200">
                            {controllerCounts[dev.id]}{" "}
                            {controllerCounts[dev.id] === 1 ? "controller" : "controllers"}
                          </span>
                        )}
                      </div>
                      <div className="mt-0.5 text-xs text-zinc-400">
                        {dev.model} · {dev.address}
                      </div>
                    </div>
                  </div>

                  {!isSelected && (
                    <button
                      type="button"
                      onClick={() => onSelectDevice(dev.id)}
                      className="shrink-0 rounded-xl border border-white/12 bg-white/6 px-3 py-1.5 text-xs font-semibold text-white hover:border-cyan-400/50 hover:bg-cyan-500/20 cursor-pointer"
                    >
                      Control
                    </button>
                  )}
                </div>

                {/* Now Playing Strip */}
                <div className="rounded-2xl border border-white/10 bg-black/35 p-3.5">
                  {!dev.paired ? (
                    <div className="flex items-center justify-between text-xs text-amber-200">
                      <span>Not paired yet</span>
                      <button
                        type="button"
                        onClick={onGoToSetup}
                        className="rounded-lg bg-amber-400 px-2.5 py-1 font-bold text-slate-950 cursor-pointer"
                      >
                        Pair Now
                      </button>
                    </div>
                  ) : !st?.connected ? (
                    <div className="flex items-center justify-between text-xs text-rose-200">
                      <span>{st?.last_error || "Connection offline"}</span>
                      <button
                        type="button"
                        onClick={() => void handleReconnect(dev.id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-white/15 bg-white/10 px-2.5 py-1 font-semibold text-white hover:bg-white/20 cursor-pointer"
                      >
                        <RefreshCw className="h-3 w-3" /> Reconnect
                      </button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-3.5">
                      {st.artwork_data_url && (
                        <img
                          src={st.artwork_data_url}
                          alt={st.title}
                          className="h-16 w-16 shrink-0 rounded-xl object-cover border border-white/10"
                        />
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-[11px] font-semibold uppercase tracking-wider text-cyan-300">
                            {isOff ? "Standby" : st.app_name || "Apple TV"}
                          </span>
                          <span className="text-[11px] text-zinc-400">{st.device_state}</span>
                        </div>
                        <div className="mt-0.5 truncate text-sm font-semibold text-white">
                          {st.series_name
                            ? `${st.series_name} · S${st.season_number ?? "?"}E${st.episode_number ?? "?"}`
                            : st.title || (isOff ? "Sleeping" : "Idle on Home Screen")}
                        </div>
                        {progressPct !== null && (
                          <div className="mt-2 space-y-1">
                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-white/10">
                              <div
                                className="h-full rounded-full bg-cyan-400"
                                style={{ width: `${progressPct}%` }}
                              />
                            </div>
                            <div className="flex justify-between text-[10px] tabular-nums text-zinc-400">
                              <span>{formatDuration(st.position)}</span>
                              <span>{formatDuration(st.total_time)}</span>
                            </div>
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>

                {/* Quick Actions */}
                {dev.paired && st?.connected && (
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 text-xs text-zinc-400">
                      {st.volume !== null && st.volume !== undefined && (
                        <span className="inline-flex items-center gap-1 rounded-lg bg-white/5 px-2.5 py-1 text-zinc-300">
                          <Volume2 className="h-3.5 w-3.5" /> {Math.round(st.volume)}%
                        </span>
                      )}
                      {!dev.capabilities.includes("app_list") && (
                        <span className="rounded-lg bg-white/5 px-2 py-1 text-[10px] text-zinc-400">
                          Remote &amp; AirPlay Only
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void sendQuickButton(dev.id, "play_pause")}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-white/12 bg-white/6 px-3 py-1.5 text-xs font-semibold text-white hover:bg-white/12 cursor-pointer"
                      >
                        {isPlaying ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                        <span>{isPlaying ? "Pause" : "Play"}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => void sendQuickButton(dev.id, isOff ? "wakeup" : "suspend")}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-white/12 bg-white/6 px-3 py-1.5 text-xs font-semibold text-white hover:bg-white/12 cursor-pointer"
                      >
                        <Power className="h-3.5 w-3.5" />
                        <span>{isOff ? "Wake" : "Sleep"}</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
