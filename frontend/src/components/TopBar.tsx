import {
  Activity,
  Film,
  Search,
  Settings,
  Tv,
  Wifi,
  WifiOff,
} from "lucide-react";
import type { AppleTVDevice, DeviceStatus, NavTab } from "../types";
import { SelectDropdown, type SelectOption } from "./ui/SelectDropdown";

interface TopBarProps {
  activeTab: NavTab;
  onTabChange: (tab: NavTab) => void;
  devices: AppleTVDevice[];
  statuses: Record<string, DeviceStatus>;
  activeDeviceId: string | null;
  onSelectDevice: (deviceId: string) => void;
  wsConnected: boolean;
}

const DESKTOP_TABS: { id: NavTab; label: string; icon: typeof Film }[] = [
  { id: "movies", label: "Browse Movies", icon: Film },
  { id: "tv", label: "Browse TV Shows", icon: Tv },
  { id: "search", label: "Search & YouTube", icon: Search },
  { id: "status", label: "Live Status", icon: Activity },
  { id: "setup", label: "Setup", icon: Settings },
];

export function statusDotColor(dev: AppleTVDevice, st?: DeviceStatus): string {
  if (!dev.paired) return "#71717a";
  if (!st?.connected) return "#ef4444";
  if (st.power_state === "Off") return "#f59e0b";
  if (st.device_state === "Playing") return "#10b981";
  return "#22d3ee";
}

export function TopBar({
  activeTab,
  onTabChange,
  devices,
  statuses,
  activeDeviceId,
  onSelectDevice,
  wsConnected,
}: TopBarProps) {
  const options: SelectOption[] = devices.map((dev) => {
    const st = statuses[dev.id];
    const nowText = !dev.paired
      ? "Needs PIN Pairing"
      : !st?.connected
      ? "Offline / Reconnecting"
      : st.power_state === "Off"
      ? "Standby"
      : st.title
      ? `${st.app_name ? `${st.app_name} · ` : ""}${st.title}`
      : st.app_name || "Home Screen";

    return {
      value: dev.id,
      label: dev.name,
      sublabel: nowText,
      dotColor: statusDotColor(dev, st),
      badge: dev.paired ? st?.device_state ?? "Ready" : "Unpaired",
    };
  });

  const activeDevice = devices.find((d) => d.id === activeDeviceId);
  const activeStatus = activeDevice ? statuses[activeDevice.id] : undefined;

  return (
    <header className="sticky top-0 z-40 border-b border-white/10 bg-[#0b0e16]/90 backdrop-blur-xl">
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5 lg:px-6">
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-400 to-indigo-500 text-slate-950 font-black shadow-lg shadow-cyan-500/20">
            TV
          </div>
          <div className="hidden sm:block leading-tight">
            <div className="text-sm font-bold tracking-tight text-white">AppleTV-HomeHub</div>
            <div className="flex items-center gap-1.5 text-[11px] text-zinc-400">
              {wsConnected ? (
                <>
                  <Wifi className="h-3 w-3 text-emerald-400" />
                  <span>LAN Live</span>
                </>
              ) : (
                <>
                  <WifiOff className="h-3 w-3 text-amber-400" />
                  <span>Reconnecting…</span>
                </>
              )}
            </div>
          </div>

          <div className="w-56 sm:w-72">
            <SelectDropdown
              ariaLabel="Active Apple TV selector"
              value={activeDeviceId ?? ""}
              options={options}
              placeholder={devices.length === 0 ? "No Apple TVs Paired" : "Choose Apple TV"}
              onChange={onSelectDevice}
              footerAction={{
                label: "Manage & Scan Apple TVs →",
                onClick: () => onTabChange("setup"),
              }}
            />
          </div>
        </div>

        <nav className="hidden lg:flex items-center gap-1 rounded-2xl border border-white/10 bg-black/30 p-1">
          {DESKTOP_TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onTabChange(tab.id)}
                className={`flex items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold transition-all cursor-pointer ${
                  active
                    ? "bg-cyan-500/20 text-cyan-200 shadow-inner ring-1 ring-cyan-400/30"
                    : "text-zinc-400 hover:bg-white/6 hover:text-zinc-100"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="flex items-center gap-2">
          {activeDevice && activeStatus?.connected && activeStatus.title && (
            <div className="hidden xl:flex items-center gap-2 rounded-xl border border-white/10 bg-white/5 px-3 py-1.5 text-xs">
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: statusDotColor(activeDevice, activeStatus) }}
              />
              <span className="max-w-[200px] truncate text-zinc-200 font-medium">
                {activeStatus.series_name
                  ? `${activeStatus.series_name} S${activeStatus.season_number ?? "?"}E${activeStatus.episode_number ?? "?"}`
                  : activeStatus.title}
              </span>
            </div>
          )}

          <button
            type="button"
            onClick={() => onTabChange("setup")}
            aria-label="Open Setup"
            className={`lg:hidden rounded-xl border p-2 transition-colors cursor-pointer ${
              activeTab === "setup"
                ? "border-cyan-400/40 bg-cyan-500/20 text-cyan-200"
                : "border-white/10 bg-white/5 text-zinc-300"
            }`}
          >
            <Settings className="h-4 w-4" />
          </button>
        </div>
      </div>
    </header>
  );
}
