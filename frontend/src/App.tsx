import { Activity, Film, Search, Smartphone, Tv } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, getOrCreateClientDeviceKey, MissingAppException } from "./api/client";
import { MediaDetailModal } from "./components/MediaDetailModal";
import { MissingAppModal } from "./components/MissingAppModal";
import { PairingModal } from "./components/PairingModal";
import { RemotePanel } from "./components/RemotePanel";
import { TopBar } from "./components/TopBar";
import { ToastViewport, type ToastMessage } from "./components/ui/Toast";
import { useHomeHubWebSocket } from "./hooks/useWebSocket";
import { CatalogBrowsePage } from "./pages/CatalogBrowsePage";
import { LiveStatusPage } from "./pages/LiveStatusPage";
import { SearchPage } from "./pages/SearchPage";
import { SetupPage } from "./pages/SetupPage";
import type {
  AppleTVDevice,
  DeviceStatus,
  InstalledApp,
  MediaItem,
  MissingAppConflict,
  NavTab,
  PairingSession,
  ProviderSummary,
  SyncStatus,
  YouTubeVideo,
} from "./types";

interface PendingLaunchRequest {
  providerId: string;
  item?: MediaItem;
  youtubeVideo?: YouTubeVideo;
  seasonNumber?: number;
  episodeNumber?: number;
  subtitle?: string;
}

const ACTIVE_DEVICE_STORAGE_KEY = "homehub.activeDeviceId";
const CATALOG_SORT_STORAGE_KEY = "homehub.catalogSortBy";
const VALID_SORT_MODES = new Set([
  "popularity",
  "rating",
  "most_voted",
  "newest",
  "oldest",
  "title",
  "title_desc",
  "random",
]);

function readSavedCatalogSort(): string | null {
  try {
    const val = window.localStorage.getItem(CATALOG_SORT_STORAGE_KEY);
    return val && VALID_SORT_MODES.has(val) ? val : null;
  } catch {
    return null;
  }
}

function writeSavedCatalogSort(sortBy: string): void {
  try {
    window.localStorage.setItem(CATALOG_SORT_STORAGE_KEY, sortBy);
  } catch {
    // ignore storage errors
  }
}

function readSavedDeviceId(): string | null {
  try {
    return window.localStorage.getItem(ACTIVE_DEVICE_STORAGE_KEY);
  } catch {
    return null;
  }
}

function writeSavedDeviceId(deviceId: string): void {
  try {
    window.localStorage.setItem(ACTIVE_DEVICE_STORAGE_KEY, deviceId);
  } catch {
    // ignore storage failures (e.g. private browsing restrictions)
  }
}

function resolveClientDeviceId(
  currentId: string | null,
  devicesList: AppleTVDevice[],
  fallbackId?: string | null
): string | null {
  if (currentId && devicesList.some((d) => d.id === currentId)) {
    return currentId;
  }
  const saved = readSavedDeviceId();
  if (saved && devicesList.some((d) => d.id === saved)) {
    return saved;
  }
  if (fallbackId && devicesList.some((d) => d.id === fallbackId)) {
    return fallbackId;
  }
  return devicesList.find((d) => d.paired)?.id ?? devicesList[0]?.id ?? null;
}

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>("movies");
  const [devices, setDevices] = useState<AppleTVDevice[]>([]);
  const [statuses, setStatuses] = useState<Record<string, DeviceStatus>>({});
  const [controllerCounts, setControllerCounts] = useState<Record<string, number>>({});
  const [activeDeviceId, setActiveDeviceId] = useState<string | null>(() => readSavedDeviceId());
  const [deviceApps, setDeviceApps] = useState<Record<string, InstalledApp[]>>({});
  const [providers, setProviders] = useState<ProviderSummary[]>([]);
  const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null);
  const [catalogSortBy, setCatalogSortBy] = useState<string>(() => readSavedCatalogSort() ?? "popularity");
  const [selectedMediaId, setSelectedMediaId] = useState<string | null>(null);
  const [preferredProviderId, setPreferredProviderId] = useState<string | undefined>(undefined);
  const [pairingSession, setPairingSession] = useState<PairingSession | null>(null);
  const [missingConflict, setMissingConflict] = useState<MissingAppConflict | null>(null);
  const [pendingLaunch, setPendingLaunch] = useState<PendingLaunchRequest | null>(null);
  const [prefillKeyboardText, setPrefillKeyboardText] = useState<string>("");
  const [toasts, setToasts] = useState<ToastMessage[]>([]);
  const [catalogRefreshSignal, setCatalogRefreshSignal] = useState(0);
  const clientDeviceKeyRef = useRef<string>(getOrCreateClientDeviceKey());
  const catalogSortRef = useRef<string>(catalogSortBy);
  const randomMutationChainRef = useRef<Promise<void>>(Promise.resolve());

  const pushToast = useCallback(
    (
      kind: "success" | "info" | "error",
      title: string,
      detail?: string,
      action?: { label: string; onClick: () => void }
    ) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
      setToasts((prev) => [...prev.slice(-3), { id, kind, title, detail, action }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 6500);
    },
    []
  );

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const loadAll = useCallback(async () => {
    try {
      const [devRes, provRes, syncRes, settingsRes] = await Promise.all([
        api.getDevices(),
        api.getProvidersMatrix(),
        api.getSyncStatus(),
        api.getSettings().catch(() => null),
      ]);
      setDevices(devRes.devices);
      setStatuses(devRes.statuses);
      setControllerCounts(devRes.controller_counts ?? {});
      setActiveDeviceId((prev) => resolveClientDeviceId(prev, devRes.devices, devRes.active_device_id));
      setProviders(provRes.providers);
      setSyncStatus(syncRes);
      if (
        !readSavedCatalogSort() &&
        settingsRes?.catalog_sort_by &&
        VALID_SORT_MODES.has(settingsRes.catalog_sort_by)
      ) {
        setCatalogSortBy(settingsRes.catalog_sort_by);
        catalogSortRef.current = settingsRes.catalog_sort_by;
        writeSavedCatalogSort(settingsRes.catalog_sort_by);
      }
      setCatalogRefreshSignal((n) => n + 1);
    } catch {
      // Initial boot tolerance
    }
  }, []);

  const handleCatalogSortChange = useCallback((nextSort: string) => {
    if (!VALID_SORT_MODES.has(nextSort)) return;
    const prevSort = catalogSortRef.current;
    const clientKey = clientDeviceKeyRef.current;

    if (nextSort === "random") {
      catalogSortRef.current = "random";
      randomMutationChainRef.current = randomMutationChainRef.current
        .then(async () => {
          await api.regenerateRandomSort(clientKey);
          setCatalogSortBy("random");
          writeSavedCatalogSort("random");
          setCatalogRefreshSignal((n) => n + 1);
        })
        .catch(() => {
          // Restore previous sort if regeneration fails
          catalogSortRef.current = prevSort;
        });
      return;
    }

    catalogSortRef.current = nextSort;
    setCatalogSortBy(nextSort);
    writeSavedCatalogSort(nextSort);
    void api.updateSettings({ catalog_sort_by: nextSort }).catch(() => undefined);

    if (prevSort === "random") {
      randomMutationChainRef.current = randomMutationChainRef.current
        .then(async () => {
          await api.releaseRandomSort(clientKey);
        })
        .catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (activeTab === "status") {
      api
        .getDevices()
        .then((res) => {
          setDevices(res.devices);
          setStatuses(res.statuses);
          setControllerCounts(res.controller_counts ?? {});
        })
        .catch(() => undefined);
    }
  }, [activeTab]);

  useEffect(() => {
    if (!activeDeviceId) return;
    api
      .getDeviceApps(activeDeviceId)
      .then((res) => {
        setDeviceApps((prev) => ({ ...prev, [activeDeviceId]: res.apps }));
      })
      .catch(() => undefined);
  }, [activeDeviceId, devices]);

  const handleWsSnapshot = useCallback(
    (
      nextDevices: AppleTVDevice[],
      nextStatuses: Record<string, DeviceStatus>,
      nextControllerCounts: Record<string, number>
    ) => {
      setDevices(nextDevices);
      setStatuses(nextStatuses);
      setControllerCounts(nextControllerCounts);
      const serverDefault =
        nextDevices.find((d) => d.is_active)?.id ?? nextDevices[0]?.id ?? null;
      setActiveDeviceId((prev) => resolveClientDeviceId(prev, nextDevices, serverDefault));
    },
    []
  );

  const handleStatusUpdate = useCallback((st: DeviceStatus) => {
    setStatuses((prev) => ({ ...prev, [st.device_id]: st }));
  }, []);

  const { wsConnected, sendWsSwipe, sendWsSelectDevice } = useHomeHubWebSocket(
    handleWsSnapshot,
    handleStatusUpdate
  );

  useEffect(() => {
    if (!activeDeviceId) return;
    writeSavedDeviceId(activeDeviceId);
    if (wsConnected) {
      sendWsSelectDevice(activeDeviceId);
    }
  }, [activeDeviceId, wsConnected, sendWsSelectDevice]);

  const handleSelectDevice = async (deviceId: string) => {
    writeSavedDeviceId(deviceId);
    setActiveDeviceId(deviceId);
    sendWsSelectDevice(deviceId);
  };

  const handleStartPair = async (deviceId: string) => {
    try {
      const session = await api.startPairing(deviceId);
      setPairingSession(session);
    } catch (err) {
      pushToast("error", "Could not start pairing", err instanceof Error ? err.message : String(err));
    }
  };

  const handleSubmitPin = async (pin: string) => {
    if (!pairingSession) return;
    const res = await api.finishPairing(pairingSession.device_id, pairingSession.session_id, pin);
    setDeviceApps((prev) => ({ ...prev, [pairingSession.device_id]: res.apps }));
    setPairingSession(null);
    await loadAll();
    pushToast("success", `Paired ${res.device.name}`, `Discovered ${res.apps.length} installed apps.`);
  };

  const handleCancelPair = async () => {
    if (!pairingSession) return;
    await api.cancelPairing(pairingSession.device_id, pairingSession.session_id).catch(() => undefined);
    setPairingSession(null);
  };

  const executeLaunch = async (req: PendingLaunchRequest, targetDeviceId?: string) => {
    const devId = targetDeviceId ?? activeDeviceId;
    if (!devId) {
      pushToast("error", "No Apple TV selected", "Pair and select an Apple TV first.");
      setActiveTab("setup");
      return;
    }

    try {
      const res = await api.launchStream({
        device_id: devId,
        provider_id: req.providerId,
        media_id: req.item?.id ?? "",
        title: req.youtubeVideo?.title ?? req.item?.title ?? "",
        subtitle: req.subtitle ?? req.youtubeVideo?.channel ?? "",
        media_type: req.youtubeVideo ? "youtube" : req.item?.media_type ?? "movie",
        season_number: req.seasonNumber ?? 0,
        episode_number: req.episodeNumber ?? 0,
        youtube_video_id: req.youtubeVideo?.video_id,
      });
      handleStatusUpdate(res.status);
      setMissingConflict(null);
      setPendingLaunch(null);
      setCatalogRefreshSignal((n) => n + 1);

      if (res.launch_method === "app_launch_fallback" && res.fallback_search_text) {
        pushToast(
          "info",
          `Opened ${res.provider_name} on ${res.device_name}`,
          `Direct episode URL unavailable for this provider—send "${res.fallback_search_text}" to TV search?`,
          {
            label: `Type "${res.fallback_search_text}" on TV`,
            onClick: () => {
              setPrefillKeyboardText(res.fallback_search_text);
              void api.sendText(devId, res.fallback_search_text, "set").catch(() => undefined);
            },
          }
        );
      } else if (res.launch_method === "apple_tv_hub") {
        pushToast(
          "success",
          `Playing on ${res.device_name}`,
          `Opened Apple TV hub for ${res.provider_name}.`
        );
      } else {
        pushToast("success", `Playing on ${res.device_name}`, `${res.provider_name} launched cleanly.`);
      }
    } catch (err) {
      if (err instanceof MissingAppException) {
        setPendingLaunch(req);
        setMissingConflict(err.conflict);
        return;
      }
      pushToast("error", "Playback launch failed", err instanceof Error ? err.message : String(err));
    }
  };

  const activeDevice = devices.find((d) => d.id === activeDeviceId);
  const activeStatus = activeDevice ? statuses[activeDevice.id] : undefined;
  const activeApps = activeDevice ? deviceApps[activeDevice.id] ?? [] : [];

  const mobileTabs: { id: NavTab; label: string; icon: typeof Film }[] = [
    { id: "movies", label: "Movies", icon: Film },
    { id: "tv", label: "TV Shows", icon: Tv },
    { id: "remote", label: "Remote", icon: Smartphone },
    { id: "search", label: "Search", icon: Search },
    { id: "status", label: "Status", icon: Activity },
  ];

  return (
    <div className="cinema-backdrop flex min-h-screen flex-col lg:h-screen lg:overflow-hidden">
      <TopBar
        activeTab={activeTab}
        onTabChange={(tab) => {
          setSelectedMediaId(null);
          setPreferredProviderId(undefined);
          setActiveTab(tab);
        }}
        devices={devices}
        statuses={statuses}
        activeDeviceId={activeDeviceId}
        onSelectDevice={(id) => void handleSelectDevice(id)}
        wsConnected={wsConnected}
      />

      <div className="flex flex-1 min-h-0">
        {/* Main Content Workspace (kept separate from the pinned Remote sidebar) */}
        <div className="relative flex min-w-0 flex-1 flex-col">
          <main className="min-w-0 flex-1 overflow-y-auto px-4 py-5 pb-24 lg:px-7 lg:py-6 lg:pb-8">
          {activeTab === "movies" && (
            <CatalogBrowsePage
              mediaType="movie"
              providers={providers}
              syncStatus={syncStatus}
              sortBy={catalogSortBy}
              onSortChange={handleCatalogSortChange}
              onSelectMedia={(item, preferredProv) => {
                setPreferredProviderId(preferredProv);
                setSelectedMediaId(item.id);
              }}
              onGoToSetup={() => setActiveTab("setup")}
              onGoToSearch={() => setActiveTab("search")}
              onCatalogUpdated={() => {
                void api.getSyncStatus().then(setSyncStatus).catch(() => undefined);
              }}
              refreshSignal={catalogRefreshSignal}
            />
          )}

          {activeTab === "tv" && (
            <CatalogBrowsePage
              mediaType="tv"
              providers={providers}
              syncStatus={syncStatus}
              sortBy={catalogSortBy}
              onSortChange={handleCatalogSortChange}
              onSelectMedia={(item, preferredProv) => {
                setPreferredProviderId(preferredProv);
                setSelectedMediaId(item.id);
              }}
              onGoToSetup={() => setActiveTab("setup")}
              onGoToSearch={() => setActiveTab("search")}
              onCatalogUpdated={() => {
                void api.getSyncStatus().then(setSyncStatus).catch(() => undefined);
              }}
              refreshSignal={catalogRefreshSignal}
            />
          )}

          {activeTab === "search" && (
            <SearchPage
              activeDevice={activeDevice}
              onSelectMedia={(item) => {
                setPreferredProviderId(undefined);
                setSelectedMediaId(item.id);
              }}
              onLaunchYouTube={async (video) => {
                await executeLaunch({ providerId: "youtube", youtubeVideo: video });
              }}
              onGoToSetup={() => setActiveTab("setup")}
              onCatalogUpdated={() => {
                void loadAll();
              }}
            />
          )}

          {activeTab === "status" && (
            <LiveStatusPage
              devices={devices}
              statuses={statuses}
              controllerCounts={controllerCounts}
              activeDeviceId={activeDeviceId}
              onSelectDevice={(id) => void handleSelectDevice(id)}
              onStatusUpdate={handleStatusUpdate}
              onGoToSetup={() => setActiveTab("setup")}
            />
          )}

          {activeTab === "setup" && (
            <SetupPage
              devices={devices}
              statuses={statuses}
              providers={providers}
              syncStatus={syncStatus}
              onRefreshAll={loadAll}
              onStartPair={handleStartPair}
              onNotify={pushToast}
            />
          )}

          {/* Mobile-only Remote Tab */}
          {activeTab === "remote" && (
            <div className="lg:hidden">
              <RemotePanel
                device={activeDevice}
                status={activeStatus}
                apps={activeApps}
                sendWsSwipe={sendWsSwipe}
                onStatusUpdate={handleStatusUpdate}
                onNotify={pushToast}
                prefillKeyboardText={prefillKeyboardText}
                onClearPrefill={() => setPrefillKeyboardText("")}
                onGoToSetup={() => setActiveTab("setup")}
                isMobileView
              />
            </div>
          )}
        </main>

        <MediaDetailModal
          mediaId={selectedMediaId}
          preferredProviderId={preferredProviderId}
          activeDevice={activeDevice}
          providers={providers}
          onClose={() => {
            setSelectedMediaId(null);
            setPreferredProviderId(undefined);
          }}
          onUpdatedItem={() => setCatalogRefreshSignal((n) => n + 1)}
          onLaunch={async (params) => {
            await executeLaunch(params);
          }}
        />

        <MissingAppModal
          conflict={missingConflict}
          providerSummary={providers.find((p) => p.id === missingConflict?.provider_id)}
          onClose={() => {
            setMissingConflict(null);
            setPendingLaunch(null);
          }}
          onRescannedAndRetry={async () => {
            await loadAll();
            if (pendingLaunch) {
              await executeLaunch(pendingLaunch);
            }
          }}
          onSwitchDeviceAndRetry={async (targetDeviceId) => {
            await handleSelectDevice(targetDeviceId);
            if (pendingLaunch) {
              await executeLaunch(pendingLaunch, targetDeviceId);
            }
          }}
          onNotify={pushToast}
        />
        </div>

        {/* Always-Pinned Desktop/Laptop Right-Hand Remote Sidebar (Zero Draggable Windows) */}
        <aside
          aria-label="Pinned Apple TV Remote"
          className="hidden lg:flex w-[344px] xl:w-[372px] shrink-0 flex-col border-l border-white/10 bg-[#0b0e16]/85 backdrop-blur-xl"
        >
          <RemotePanel
            device={activeDevice}
            status={activeStatus}
            apps={activeApps}
            sendWsSwipe={sendWsSwipe}
            onStatusUpdate={handleStatusUpdate}
            onNotify={pushToast}
            prefillKeyboardText={prefillKeyboardText}
            onClearPrefill={() => setPrefillKeyboardText("")}
            onGoToSetup={() => setActiveTab("setup")}
          />
        </aside>
      </div>

      {/* Mobile Bottom Navigation Bar */}
      <nav
        aria-label="Mobile navigation"
        className="fixed bottom-0 left-0 right-0 z-40 grid grid-cols-5 border-t border-white/10 bg-[#0a0d14]/95 px-2 py-1.5 backdrop-blur-xl lg:hidden"
      >
        {mobileTabs.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`flex flex-col items-center justify-center gap-0.5 rounded-xl py-1.5 text-[10px] font-semibold transition-colors cursor-pointer ${
                active ? "text-cyan-300 bg-cyan-500/15" : "text-zinc-400"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </nav>

      {/* Pairing Modal & Notifications */}

      <PairingModal
        session={pairingSession}
        onSubmitPin={handleSubmitPin}
        onCancel={handleCancelPair}
      />

      <ToastViewport toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}
export default App;
