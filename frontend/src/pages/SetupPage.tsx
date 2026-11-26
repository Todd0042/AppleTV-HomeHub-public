import {
  CheckCircle2,
  Database,
  Download,
  ExternalLink,
  KeyRound,
  Pause,
  Play,
  QrCode,
  Radar,
  RefreshCw,
  Save,
  Send,
  ShieldAlert,
  Trash2,
  Tv,
  Wifi,
} from "lucide-react";
import { useEffect, useState } from "react";
import { api, lanQrUrl } from "../api/client";
import { SelectDropdown } from "../components/ui/SelectDropdown";
import type { AppleTVDevice, DeviceStatus, ProviderSummary, SettingsSummary, SyncStatus } from "../types";

interface SetupPageProps {
  devices: AppleTVDevice[];
  statuses: Record<string, DeviceStatus>;
  providers: ProviderSummary[];
  syncStatus: SyncStatus | null;
  onRefreshAll: () => Promise<void>;
  onStartPair: (deviceId: string) => Promise<void>;
  onNotify: (kind: "success" | "info" | "error", title: string, detail?: string) => void;
}

const REGION_OPTIONS = [
  { value: "US", label: "United States (US)" },
  { value: "CA", label: "Canada (CA)" },
  { value: "GB", label: "United Kingdom (GB)" },
  { value: "AU", label: "Australia (AU)" },
];

export function SetupPage({
  devices,
  statuses,
  providers,
  syncStatus,
  onRefreshAll,
  onStartPair,
  onNotify,
}: SetupPageProps) {
  const [scanning, setScanning] = useState(false);
  const [manualIp, setManualIp] = useState("");
  const [settings, setSettings] = useState<SettingsSummary | null>(null);
  const [tmdbInput, setTmdbInput] = useState("");
  const [watchmodeInput, setWatchmodeInput] = useState("");
  const [dtddInput, setDtddInput] = useState("");
  const [regionInput, setRegionInput] = useState("US");
  const [savingSettings, setSavingSettings] = useState(false);
  const [syncingBatch, setSyncingBatch] = useState(false);
  const [cachingLinks, setCachingLinks] = useState(false);
  const [enrichingAdvisories, setEnrichingAdvisories] = useState(false);
  const [testDeviceId, setTestDeviceId] = useState("");
  const [testUrl, setTestUrl] = useState("youtube://watch?v=dQw4w9WgXcQ");
  const [selectedQrUrl, setSelectedQrUrl] = useState("");
  const [qrLoadError, setQrLoadError] = useState(false);
  const [handingOff, setHandingOff] = useState(false);

  const handleClusterHandoff = async (targetPeer?: string) => {
    setHandingOff(true);
    try {
      const res = await api.handoffCluster(targetPeer);
      onNotify("info", res.message, "Page will automatically switch to the peer once it takes over.");
    } catch (err) {
      onNotify("error", "Handoff failed", err instanceof Error ? err.message : String(err));
      setHandingOff(false);
    }
  };

  const loadSettings = async () => {
    try {
      const s = await api.getSettings();
      setSettings(s);
      setRegionInput(s.watch_region || "US");
      setQrLoadError(false);
      setSelectedQrUrl((prev) => (prev && s.lan_urls.includes(prev) ? prev : s.lan_urls[0] ?? ""));
    } catch {
      // ignore
    }
  };

  useEffect(() => {
    void loadSettings();
  }, []);

  useEffect(() => {
    if (!testDeviceId && devices.length > 0) {
      setTestDeviceId(devices.find((d) => d.paired)?.id ?? devices[0].id);
    }
  }, [devices, testDeviceId]);

  const handleScan = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setScanning(true);
    try {
      const hosts = manualIp.trim()
        ? manualIp
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
        : undefined;
      const res = await api.scanDevices(hosts);
      await onRefreshAll();
      onNotify("success", `Scan complete (${res.discovered.length} Apple TVs found)`);
    } catch (err) {
      onNotify("error", "LAN scan failed", err instanceof Error ? err.message : String(err));
    } finally {
      setScanning(false);
    }
  };

  const handleRescanApps = async (deviceId: string, name: string) => {
    try {
      const res = await api.rescanDeviceApps(deviceId);
      await onRefreshAll();
      onNotify("success", `Synced ${res.apps.length} apps on ${name}`);
    } catch (err) {
      onNotify("error", `Failed scanning apps on ${name}`, err instanceof Error ? err.message : String(err));
    }
  };

  const handleRemoveDevice = async (deviceId: string, name: string) => {
    try {
      await api.removeDevice(deviceId);
      await onRefreshAll();
      onNotify("info", `Removed ${name}`);
    } catch (err) {
      onNotify("error", "Remove failed", err instanceof Error ? err.message : String(err));
    }
  };

  const handleToggleProvider = async (providerId: string, enabled: boolean) => {
    try {
      await api.toggleProvider(providerId, enabled);
      await onRefreshAll();
    } catch (err) {
      onNotify("error", "Provider update failed", err instanceof Error ? err.message : String(err));
    }
  };

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingSettings(true);
    try {
      const payload: {
        tmdb_api_key?: string;
        watchmode_api_key?: string;
        dtdd_api_key?: string;
        watch_region?: string;
      } = { watch_region: regionInput };
      if (tmdbInput.trim()) payload.tmdb_api_key = tmdbInput.trim();
      if (watchmodeInput.trim()) payload.watchmode_api_key = watchmodeInput.trim();
      if (dtddInput.trim()) payload.dtdd_api_key = dtddInput.trim();

      const updated = await api.updateSettings(payload);
      setSettings(updated);
      setTmdbInput("");
      setWatchmodeInput("");
      setDtddInput("");
      await onRefreshAll();
      onNotify("success", "Settings saved");
    } catch (err) {
      onNotify("error", "Failed saving settings", err instanceof Error ? err.message : String(err));
    } finally {
      setSavingSettings(false);
    }
  };

  const handleSyncNow = async () => {
    setSyncingBatch(true);
    try {
      const st = await api.runSyncBatch();
      await onRefreshAll();
      onNotify("success", `Catalog batch synced (${st.last_batch_count} titles updated)`);
    } catch (err) {
      onNotify("error", "Catalog sync failed", err instanceof Error ? err.message : String(err));
    } finally {
      setSyncingBatch(false);
    }
  };

  const handleTogglePause = async () => {
    if (!syncStatus) return;
    await api.setSyncPaused(!syncStatus.paused);
    await onRefreshAll();
  };

  const handleCacheWatchLinks = async () => {
    setCachingLinks(true);
    try {
      const res = await api.cacheWatchLinksBatch(100);
      await onRefreshAll();
      onNotify(
        "success",
        `Cached ${res.links_saved} direct watch links`,
        `Checked ${res.titles_checked} catalog titles and stored links in local DB.`
      );
    } catch (err) {
      onNotify("error", "Watch link caching failed", err instanceof Error ? err.message : String(err));
    } finally {
      setCachingLinks(false);
    }
  };

  const handleEnrichAdvisories = async () => {
    setEnrichingAdvisories(true);
    try {
      const res = await api.enrichAdvisoriesBatch(100);
      await onRefreshAll();
      onNotify(
        "success",
        `Enriched ${res.titles_checked} titles with advisories`,
        `Merged ${res.reasons_added} rating reasons from DoesTheDogDie into local DB.`
      );
    } catch (err) {
      onNotify("error", "Advisory enrichment failed", err instanceof Error ? err.message : String(err));
    } finally {
      setEnrichingAdvisories(false);
    }
  };

  const handleDeepLinkTest = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!testDeviceId || !testUrl.trim()) return;
    try {
      const res = await api.testDeepLink({ device_id: testDeviceId, target_url: testUrl.trim() });
      onNotify("success", `Launched ${res.launched}`);
    } catch (err) {
      onNotify("error", "Deep link failed", err instanceof Error ? err.message : String(err));
    }
  };

  const deviceTestOptions = devices.map((d) => ({
    value: d.id,
    label: d.name,
    sublabel: d.address,
  }));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-white">Household Setup &amp; Diagnostics</h1>
        <p className="mt-1 text-xs text-zinc-400">
          Discover local Apple TVs, pair via on-screen PIN, manage your 11 streaming providers, and configure local catalog sync.
        </p>
      </div>

      {/* Step 1: Apple TV Discovery & Pairing */}
      <section className="glass-panel rounded-3xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Radar className="h-4 w-4 text-cyan-300" />
              <span>1. Discover &amp; Pair Household Apple TVs</span>
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              Scans mDNS on your local LAN automatically, or enter comma-separated IP addresses manually.
            </p>
          </div>
        </div>

        <form onSubmit={handleScan} className="flex flex-col gap-2.5 sm:flex-row">
          <input
            type="text"
            value={manualIp}
            onChange={(e) => setManualIp(e.target.value)}
            placeholder="Optional static IP(s), e.g. 192.168.1.41, 192.168.1.42 (leave blank for mDNS scan)"
            className="flex-1 rounded-xl border border-white/12 bg-[#0c1019] px-3.5 py-2 text-xs text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
          />
          <button
            type="submit"
            disabled={scanning}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-cyan-500 px-5 py-2.5 text-xs font-bold text-slate-950 hover:bg-cyan-400 disabled:opacity-50 cursor-pointer"
          >
            <Radar className={`h-4 w-4 ${scanning ? "animate-spin" : ""}`} />
            <span>{scanning ? "Scanning LAN…" : "Scan Network"}</span>
          </button>
        </form>

        {devices.length > 0 && (
          <div className="space-y-2.5">
            {devices.map((dev) => {
              const st = statuses[dev.id];
              const supportsApps = dev.capabilities.includes("app_list");
              return (
                <div
                  key={dev.id}
                  className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-white/10 bg-black/30 p-3.5"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <Tv className="h-5 w-5 shrink-0 text-cyan-300" />
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="font-semibold text-sm text-white truncate">{dev.name}</span>
                        {dev.paired ? (
                          <span className="inline-flex items-center gap-1 rounded-md bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-200">
                            <CheckCircle2 className="h-3 w-3" /> Paired
                          </span>
                        ) : (
                          <span className="rounded-md bg-amber-500/20 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                            Unpaired
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-zinc-400">
                        {dev.model} · {dev.address} · {dev.os_name} {dev.os_version} ·{" "}
                        {st?.connected ? "Connected" : "Idle/Offline"}
                        {dev.paired_protocols.length > 0 ? ` · ${dev.paired_protocols.join(", ")}` : ""}
                      </div>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {!dev.paired ? (
                      <button
                        type="button"
                        aria-label={`Pair ${dev.name}`}
                        onClick={() => void onStartPair(dev.id)}
                        className="inline-flex items-center gap-1.5 rounded-xl bg-amber-400 px-3.5 py-1.5 text-xs font-bold text-slate-950 hover:bg-amber-300 cursor-pointer"
                      >
                        <KeyRound className="h-3.5 w-3.5" />
                        <span>Pair PIN</span>
                      </button>
                    ) : (
                      <>
                        {dev.capabilities.includes("now_playing") && !dev.paired_protocols.includes("AirPlay") && (
                          <button
                            type="button"
                            onClick={() => void onStartPair(dev.id)}
                            className="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/35 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-100 hover:bg-amber-500/25 cursor-pointer"
                          >
                            <KeyRound className="h-3.5 w-3.5" />
                            <span>Pair AirPlay</span>
                          </button>
                        )}
                        {supportsApps && (
                          <button
                            type="button"
                            onClick={() => void handleRescanApps(dev.id, dev.name)}
                            className="inline-flex items-center gap-1.5 rounded-xl border border-white/12 bg-white/5 px-3 py-1.5 text-xs font-semibold text-zinc-200 hover:bg-white/12 cursor-pointer"
                          >
                            <RefreshCw className="h-3.5 w-3.5" />
                            <span>Re-scan Apps</span>
                          </button>
                        )}
                      </>
                    )}
                    <button
                      type="button"
                      aria-label={`Remove ${dev.name}`}
                      onClick={() => void handleRemoveDevice(dev.id, dev.name)}
                      className="rounded-xl border border-white/10 bg-white/5 p-1.5 text-zinc-400 hover:border-rose-400/40 hover:text-rose-300 cursor-pointer"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Step 2: 11 Streaming Providers & Per-Device Matrix */}
      <section className="glass-panel rounded-3xl p-5 space-y-4">
        <div>
          <h2 className="text-base font-bold text-white">2. Household Streaming Providers (11 Supported)</h2>
          <p className="mt-0.5 text-xs text-zinc-400">
            Providers installed on any Apple TV are enabled automatically. You can also toggle missing providers on so search includes them—HomeHub will remind you which Apple TV needs the app installed before playing.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {providers.map((prov) => (
            <div
              key={prov.id}
              className={`flex flex-col justify-between gap-2.5 rounded-2xl border p-3.5 transition-colors ${
                prov.enabled
                  ? "border-cyan-400/35 bg-cyan-500/8"
                  : "border-white/10 bg-black/25 opacity-80"
              }`}
            >
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5">
                  <span
                    className="flex h-7 w-7 items-center justify-center rounded-lg text-[11px] font-black text-white shadow"
                    style={{ backgroundColor: prov.accent_color }}
                  >
                    {prov.short_label}
                  </span>
                  <div>
                    <div className="text-sm font-semibold text-white">{prov.name}</div>
                    <div className="text-[11px] text-zinc-400">
                      {prov.installed_on.length > 0
                        ? `Installed on ${prov.installed_on.map((d) => d.name).join(", ")}`
                        : "Not detected on paired TVs"}
                    </div>
                  </div>
                </div>

                <button
                  type="button"
                  onClick={() => void handleToggleProvider(prov.id, !prov.enabled)}
                  className={`rounded-xl px-3 py-1.5 text-xs font-bold transition-colors cursor-pointer ${
                    prov.enabled
                      ? "bg-cyan-500 text-slate-950 hover:bg-cyan-400"
                      : "border border-white/15 bg-white/8 text-zinc-200 hover:bg-white/15"
                  }`}
                >
                  {prov.enabled ? "Enabled" : "Add Provider"}
                </button>
              </div>

              {prov.enabled && prov.missing_on.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-400/25 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-100">
                  <span>
                    Missing on: <strong>{prov.missing_on.map((d) => d.name).join(", ")}</strong> (install &amp; sign in reminder active)
                  </span>
                  <button
                    type="button"
                    onClick={() =>
                      void api
                        .openAppStore(prov.missing_on[0].id, prov.id)
                        .then(() => onNotify("info", `Opened App Store on ${prov.missing_on[0].name}`))
                        .catch((err) => onNotify("error", "App Store launch failed", err.message))
                    }
                    className="inline-flex items-center gap-1 rounded-lg bg-amber-400 px-2 py-1 text-[10px] font-bold text-slate-950 hover:bg-amber-300 cursor-pointer"
                  >
                    <Download className="h-3 w-3" /> Open Store
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Step 3: Local Catalog Sync & Metadata API Keys */}
      <section className="glass-panel rounded-3xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-white flex items-center gap-2">
              <Database className="h-4 w-4 text-cyan-300" />
              <span>3. Local Media Catalog &amp; API Configuration</span>
            </h2>
            <p className="mt-0.5 text-xs text-zinc-400">
              Auto-caches SQLite metadata, posters, Watchmode deep links, Apple TV Hub links, and DTDD advisories in parallel at each service&apos;s maximum permitted rate with automatic <code className="rounded bg-white/10 px-1 py-0.5 text-cyan-200">429 Retry-After</code> and quota backoff. For TMDB&apos;s Application URL field, use{" "}
              <code className="rounded bg-white/10 px-1.5 py-0.5 text-cyan-200">
                http://localhost:{settings?.port ?? 8484}
              </code>{" "}
              or your GitHub repo URL.
            </p>
          </div>
        </div>

        {syncStatus && (
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              {[
                ["Local Movies", syncStatus.catalog.movies],
                ["Local TV Shows", syncStatus.catalog.tv_shows],
                ["Direct Links", syncStatus.catalog.deep_links],
                ["Advisories Cached", syncStatus.catalog.dtdd_enriched ?? 0],
                ["Cached Posters", `${syncStatus.artwork_cache.files} (${syncStatus.artwork_cache.size_mb} MB)`],
                ["Sync Status", syncStatus.running ? "Syncing…" : syncStatus.paused ? "Paused" : syncStatus.tmdb_configured ? "Auto-Caching" : "Needs TMDB Key"],
              ].map(([label, val]) => (
                <div key={String(label)} className="rounded-2xl border border-white/10 bg-black/30 p-3">
                  <div className="text-[11px] text-zinc-400">{label}</div>
                  <div className="mt-0.5 text-sm font-bold text-white">{val}</div>
                </div>
              ))}
            </div>

            {syncStatus.limiters && (
              <div className="flex flex-wrap gap-2 text-[11px] text-zinc-300">
                {syncStatus.limiters.tmdb && (
                  <span className="rounded-xl border border-white/10 bg-black/25 px-2.5 py-1">
                    <strong className="text-cyan-200">TMDB</strong> {syncStatus.limiters.tmdb.current_rps} req/s ({syncStatus.limiters.tmdb.concurrency}×)
                    {syncStatus.limiters.tmdb.blocked_until ? " · 429 cooldown" : ""}
                  </span>
                )}
                {syncStatus.limiters.watchmode && (
                  <span className="rounded-xl border border-white/10 bg-black/25 px-2.5 py-1">
                    <strong className="text-cyan-200">Watchmode</strong>{" "}
                    {syncStatus.limiters.watchmode.quota_remaining != null && syncStatus.limiters.watchmode.quota_limit != null
                      ? `${syncStatus.limiters.watchmode.quota_remaining}/${syncStatus.limiters.watchmode.quota_limit} credits left`
                      : `${syncStatus.limiters.watchmode.current_rps} req/s`}
                    {syncStatus.limiters.watchmode.background_allowed === false ? " · reserve hold" : ""}
                  </span>
                )}
                {syncStatus.limiters.dtdd && (
                  <span className="rounded-xl border border-white/10 bg-black/25 px-2.5 py-1">
                    <strong className="text-cyan-200">DTDD</strong> {syncStatus.limiters.dtdd.current_rps} req/s ({syncStatus.limiters.dtdd.concurrency}×)
                    {syncStatus.limiters.dtdd.blocked_until ? " · 429 cooldown" : ""}
                  </span>
                )}
                {syncStatus.limiters.itunes && (
                  <span className="rounded-xl border border-white/10 bg-black/25 px-2.5 py-1">
                    <strong className="text-cyan-200">iTunes</strong> ~{Math.round(syncStatus.limiters.itunes.current_rps * 60)}/min
                    {syncStatus.limiters.itunes.blocked_until ? " · 429 cooldown" : ""}
                  </span>
                )}
              </div>
            )}
          </div>
        )}

        <form onSubmit={handleSaveSettings} className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          <div>
            <label className="mb-1 block text-xs font-semibold text-zinc-300">
              TMDB API Key {settings?.has_tmdb_key ? `(${settings.tmdb_key_masked})` : "(Required for Catalog)"}
            </label>
            <input
              type="password"
              value={tmdbInput}
              onChange={(e) => setTmdbInput(e.target.value)}
              placeholder={settings?.has_tmdb_key ? "Leave blank to keep existing key" : "Paste TMDB API key or Read Token"}
              className="w-full rounded-xl border border-white/12 bg-[#0c1019] px-3 py-2 text-xs text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-zinc-300">
              Watchmode Key {settings?.has_watchmode_key ? `(${settings.watchmode_key_masked})` : "(Optional Deep Links)"}
            </label>
            <input
              type="password"
              value={watchmodeInput}
              onChange={(e) => setWatchmodeInput(e.target.value)}
              placeholder={settings?.has_watchmode_key ? "Leave blank to keep existing key" : "Optional Watchmode key"}
              className="w-full rounded-xl border border-white/12 bg-[#0c1019] px-3 py-2 text-xs text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
            />
          </div>

          <div>
            <div className="mb-1 flex items-center justify-between gap-2">
              <label className="block text-xs font-semibold text-zinc-300">
                DoesTheDogDie Key {settings?.has_dtdd_key ? `(${settings.dtdd_key_masked})` : "(Optional Advisories)"}
              </label>
              <a
                href="https://www.doesthedogdie.com/profile"
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 text-[11px] font-semibold text-cyan-300 hover:text-cyan-200"
              >
                <span>Get Key</span>
                <ExternalLink className="h-3 w-3" />
              </a>
            </div>
            <input
              type="password"
              value={dtddInput}
              onChange={(e) => setDtddInput(e.target.value)}
              placeholder={settings?.has_dtdd_key ? "Leave blank to keep existing key" : "Optional DoesTheDogDie API key"}
              className="w-full rounded-xl border border-white/12 bg-[#0c1019] px-3 py-2 text-xs text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-zinc-300">Watch Region</label>
            <SelectDropdown
              ariaLabel="Watch Region"
              value={regionInput}
              options={REGION_OPTIONS}
              onChange={setRegionInput}
            />
          </div>

          <div className="md:col-span-2 xl:col-span-4 flex flex-wrap items-center gap-2.5 pt-1">
            <button
              type="submit"
              disabled={savingSettings}
              className="inline-flex items-center gap-2 rounded-xl bg-cyan-500 px-4 py-2 text-xs font-bold text-slate-950 hover:bg-cyan-400 cursor-pointer"
            >
              <Save className="h-3.5 w-3.5" />
              <span>{savingSettings ? "Saving…" : "Save API & Region Settings"}</span>
            </button>

            <button
              type="button"
              disabled={syncingBatch || !syncStatus?.tmdb_configured}
              onClick={() => void handleSyncNow()}
              className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/8 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15 disabled:opacity-45 cursor-pointer"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${syncingBatch ? "animate-spin" : ""}`} />
              <span>{syncingBatch ? "Syncing Batch…" : "Sync Batch Now"}</span>
            </button>

            <button
              type="button"
              disabled={cachingLinks || !settings?.has_watchmode_key}
              onClick={() => void handleCacheWatchLinks()}
              className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/8 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15 disabled:opacity-45 cursor-pointer"
            >
              <Download className={`h-3.5 w-3.5 ${cachingLinks ? "animate-bounce" : ""}`} />
              <span>{cachingLinks ? "Caching Links…" : "Cache Watch Links (100)"}</span>
            </button>

            <button
              type="button"
              disabled={enrichingAdvisories || !settings?.has_dtdd_key}
              onClick={() => void handleEnrichAdvisories()}
              className="inline-flex items-center gap-2 rounded-xl border border-white/15 bg-white/8 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15 disabled:opacity-45 cursor-pointer"
            >
              <ShieldAlert className={`h-3.5 w-3.5 ${enrichingAdvisories ? "animate-pulse" : ""}`} />
              <span>{enrichingAdvisories ? "Enriching Advisories…" : "Enrich Advisories (100)"}</span>
            </button>

            <button
              type="button"
              onClick={() => void handleTogglePause()}
              className="inline-flex items-center gap-2 rounded-xl border border-white/12 bg-white/5 px-4 py-2 text-xs font-semibold text-zinc-200 hover:bg-white/10 cursor-pointer"
            >
              {syncStatus?.paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
              <span>{syncStatus?.paused ? "Resume Background Sync" : "Pause Background Sync"}</span>
            </button>
          </div>
        </form>
      </section>

      {/* Step 4: LAN Access URLs, Mobile QR Connect & Deep-Link Tester */}
      <section className="glass-panel rounded-3xl p-5 space-y-4">
        <h2 className="text-base font-bold text-white flex items-center gap-2">
          <Wifi className="h-4 w-4 text-cyan-300" />
          <span>4. LAN Access URLs, Failover Cluster &amp; Deep-Link Tester</span>
        </h2>

        {settings?.cluster && (
          <div className="space-y-3 rounded-2xl border border-white/10 bg-black/30 px-4 py-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-white">
                    Active Host: <code className="text-cyan-200">{settings.cluster.hostname}</code>
                  </span>
                  {settings.cluster.node_priority !== undefined && (
                    <span className="rounded-md bg-white/10 px-2 py-0.5 text-[10px] font-semibold text-zinc-200">
                      Priority {settings.cluster.node_priority}
                    </span>
                  )}
                  {settings.cluster.is_default && (
                    <span className="rounded-md bg-cyan-500/20 px-2 py-0.5 text-[10px] font-semibold text-cyan-200">
                      Default Host
                    </span>
                  )}
                  {settings.cluster.mdns_alias_active && settings.cluster.mdns_alias && (
                    <span className="rounded-md bg-emerald-500/20 px-2 py-0.5 text-[10px] font-semibold text-emerald-200">
                      {settings.cluster.mdns_alias} live
                    </span>
                  )}
                </div>
                <div className="text-[11px] text-zinc-400">
                  {settings.cluster.cluster_enabled ? (
                    <>
                      Standby Peer:{" "}
                      <span className={settings.cluster.peer_reachable ? "text-emerald-300" : "text-amber-300"}>
                        {settings.cluster.peer_hostname || settings.cluster.peer_url} (
                        {settings.cluster.peer_reachable
                          ? settings.cluster.peer_role || "online"
                          : "offline / unreachable"}
                        )
                      </span>
                      {settings.cluster.node_count && settings.cluster.node_count > 2
                        ? ` · ${settings.cluster.node_count} nodes configured`
                        : ""}
                      {settings.cluster.last_sync_at ? ` · Last DB sync: ${settings.cluster.last_sync_at}` : ""}
                    </>
                  ) : (
                    "Single-node mode (set HOMEHUB_CLUSTER_PEERS / HOMEHUB_SYNC_PEERS in ~/.config/appletv-homehub/sync.env to scale across 2..N servers)."
                  )}
                </div>
              </div>
              {settings.cluster.can_handoff && (
                <button
                  type="button"
                  disabled={handingOff}
                  onClick={() => void handleClusterHandoff()}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/40 bg-cyan-500/15 px-3.5 py-1.5 text-xs font-semibold text-cyan-100 hover:bg-cyan-500/25 disabled:opacity-50 cursor-pointer"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${handingOff ? "animate-spin" : ""}`} />
                  <span>{handingOff ? "Handing Off…" : "Hand Off to Peer"}</span>
                </button>
              )}
            </div>

            {settings.cluster.cluster_enabled && settings.cluster.peers && settings.cluster.peers.length > 0 && (
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                {settings.cluster.peers.map((peer) => (
                  <div
                    key={peer.url}
                    data-testid="cluster-peer-card"
                    className="flex items-center justify-between gap-2 rounded-xl border border-white/10 bg-white/[0.03] px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5 font-medium text-zinc-200 truncate">
                        <span
                          className={`h-2 w-2 shrink-0 rounded-full ${
                            peer.reachable ? "bg-emerald-400" : "bg-zinc-600"
                          }`}
                        />
                        <span className="truncate">{peer.hostname || peer.url}</span>
                        <span className="text-[10px] text-zinc-400">· p{peer.node_priority}</span>
                      </div>
                      <div className="truncate text-[10px] text-zinc-500">
                        {peer.reachable ? peer.role || "online" : "offline"} · {peer.url}
                      </div>
                    </div>
                    {settings.cluster?.role === "active" &&
                      peer.reachable &&
                      peer.role === "standby" &&
                      (settings.cluster?.peers?.length ?? 0) > 1 && (
                        <button
                          type="button"
                          disabled={handingOff}
                          onClick={() => void handleClusterHandoff(peer.primary_url || peer.url)}
                          className="shrink-0 rounded-lg border border-cyan-400/35 bg-cyan-500/10 px-2 py-1 text-[10px] font-semibold text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50 cursor-pointer"
                        >
                          Hand Off Here
                        </button>
                      )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {settings?.lan_urls && settings.lan_urls.length > 0 && (
          <div className="flex flex-col gap-4 rounded-2xl border border-white/10 bg-white/[0.03] p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="space-y-2.5 min-w-0">
              <div className="flex items-center gap-2 text-xs font-semibold text-white">
                <QrCode className="h-4 w-4 text-cyan-300" />
                <span>Open on Phone (Same Home Wi-Fi)</span>
              </div>
              <p className="text-xs leading-relaxed text-zinc-400">
                Scan the QR code with your phone&apos;s camera or tap a LAN URL below to switch which address it
                encodes. If the page times out, allow TCP port <code className="text-zinc-200">{settings.port}</code>{" "}
                in your local firewall.
              </p>
              <div className="flex flex-wrap gap-2">
                {settings.lan_urls.map((url) => {
                  const activeUrl = (selectedQrUrl || settings.lan_urls[0]) === url;
                  return (
                    <button
                      key={url}
                      type="button"
                      aria-pressed={activeUrl}
                      onClick={() => {
                        setQrLoadError(false);
                        setSelectedQrUrl(url);
                      }}
                      className={`rounded-xl border px-3 py-1.5 font-mono text-xs transition-colors cursor-pointer ${
                        activeUrl
                          ? "border-cyan-400/60 bg-cyan-500/20 text-cyan-100 ring-1 ring-cyan-400/30"
                          : "border-white/12 bg-black/40 text-cyan-200 hover:border-white/25 hover:bg-black/60"
                      }`}
                    >
                      {url}
                    </button>
                  );
                })}
              </div>
            </div>

            {settings.qr_available && (selectedQrUrl || settings.lan_urls[0]) && !qrLoadError && (
              <div className="flex shrink-0 flex-col items-center gap-1.5 self-start sm:self-center">
                <div className="rounded-2xl bg-white p-2.5 shadow-xl shadow-black/40">
                  <img
                    src={lanQrUrl(selectedQrUrl || settings.lan_urls[0])}
                    alt="QR code to open AppleTV-HomeHub on phone"
                    className="block h-36 w-36"
                    onError={() => setQrLoadError(true)}
                  />
                </div>
                <span className="text-[11px] font-medium text-zinc-400">Scan to connect on phone</span>
              </div>
            )}
          </div>
        )}

        <form onSubmit={handleDeepLinkTest} className="grid grid-cols-1 gap-2.5 sm:grid-cols-4">
          <SelectDropdown
            ariaLabel="Deep-link test device"
            value={testDeviceId}
            options={deviceTestOptions}
            placeholder="Choose TV"
            onChange={setTestDeviceId}
          />
          <input
            type="text"
            value={testUrl}
            onChange={(e) => setTestUrl(e.target.value)}
            placeholder="Deep link URL or bundle ID (e.g. youtube://watch?v=...)"
            className="sm:col-span-2 rounded-xl border border-white/12 bg-[#0c1019] px-3 py-2 text-xs text-white placeholder-zinc-500 focus:border-cyan-400/60 focus:outline-none"
          />
          <button
            type="submit"
            disabled={!testDeviceId}
            className="inline-flex items-center justify-center gap-2 rounded-xl border border-cyan-400/40 bg-cyan-500/20 px-4 py-2 text-xs font-semibold text-cyan-100 hover:bg-cyan-500/30 disabled:opacity-45 cursor-pointer"
          >
            <Send className="h-3.5 w-3.5" />
            <span>Test Launch</span>
          </button>
        </form>
      </section>
    </div>
  );
}
