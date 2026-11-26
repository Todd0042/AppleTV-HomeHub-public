import type {
  AppleTVDevice,
  CatalogFacets,
  ClusterStatus,
  DateNightHistoryEntry,
  DateNightPickResult,
  DeviceStatus,
  EpisodeItem,
  InstalledApp,
  MediaItem,
  MissingAppConflict,
  PairingSession,
  PlayHistoryItem,
  ProviderSummary,
  SettingsSummary,
  SyncStatus,
  YouTubeVideo,
} from "../types";

const PEER_URLS_STORAGE_KEY = "homehub.peerUrls";
const CLIENT_DEVICE_KEY_STORAGE_KEY = "homehub.clientDeviceKey";
let failoverInFlight = false;

export function getOrCreateClientDeviceKey(): string {
  try {
    const existing = window.localStorage.getItem(CLIENT_DEVICE_KEY_STORAGE_KEY);
    if (existing && existing.trim()) return existing.trim();
    const generated =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID()
        : `dev-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
    window.localStorage.setItem(CLIENT_DEVICE_KEY_STORAGE_KEY, generated);
    return generated;
  } catch {
    return `dev-${Math.random().toString(36).slice(2, 10)}`;
  }
}

export function cachePeerUrls(urls: string[] | undefined): void {
  if (!Array.isArray(urls) || urls.length === 0) return;
  try {
    const clean = urls.filter((u) => typeof u === "string" && /^https?:\/\//i.test(u));
    if (clean.length > 0) {
      window.localStorage.setItem(PEER_URLS_STORAGE_KEY, JSON.stringify(Array.from(new Set(clean))));
    }
  } catch {
    // ignore storage restrictions
  }
}

export function readCachedPeerUrls(): string[] {
  try {
    const raw = window.localStorage.getItem(PEER_URLS_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((u): u is string => typeof u === "string") : [];
  } catch {
    return [];
  }
}

async function fetchJsonWithTimeout(url: string, timeoutMs: number): Promise<Record<string, unknown> | null> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, { cache: "no-store", signal: controller.signal });
    if (!res.ok) return null;
    return (await res.json()) as Record<string, unknown>;
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
  }
}

/**
 * Trigger automatic reload/failover when an action fails because this server demoted to standby
 * or went offline while the peer took over.
 */
export async function triggerFailoverReload(): Promise<void> {
  if (failoverInFlight) return;
  failoverInFlight = true;
  try {
    const localHealth = await fetchJsonWithTimeout("/api/health", 1200);
    if (localHealth && localHealth.app === "AppleTV-HomeHub") {
      if (Array.isArray(localHealth.peer_urls)) {
        cachePeerUrls(localHealth.peer_urls as string[]);
      }
      if (localHealth.role === "active") {
        // Local server is still active; transient endpoint error, do not reload.
        failoverInFlight = false;
        return;
      }
      // Local server is in standby/draining -> reloading hits the 302 redirect (or 503 retry page).
      window.location.reload();
      return;
    }

    // Current server is unreachable (rebooting/crashed): probe cached peer URLs directly via LAN-only CORS.
    const candidates = readCachedPeerUrls().filter((u) => {
      try {
        return new URL(u).origin !== window.location.origin;
      } catch {
        return false;
      }
    });
    for (const candidate of candidates) {
      const peerHealth = await fetchJsonWithTimeout(`${candidate.replace(/\/+$/, "")}/api/health`, 1500);
      if (peerHealth && peerHealth.app === "AppleTV-HomeHub" && peerHealth.role === "active") {
        const targetBase =
          typeof peerHealth.primary_url === "string" && peerHealth.primary_url.startsWith("http")
            ? peerHealth.primary_url.replace(/\/+$/, "")
            : candidate.replace(/\/+$/, "");
        window.location.replace(`${targetBase}${window.location.pathname}${window.location.search}`);
        return;
      }
    }

    // Fallback: reload current URL so browser retries or lands on standby redirect once host returns.
    window.location.reload();
  } catch {
    failoverInFlight = false;
  }
}

export async function refreshClusterPeersCache(): Promise<ClusterStatus | null> {
  const data = await fetchJsonWithTimeout("/api/health", 1500);
  if (data && data.app === "AppleTV-HomeHub") {
    if (Array.isArray(data.peer_urls)) {
      cachePeerUrls(data.peer_urls as string[]);
    }
    return data as unknown as ClusterStatus;
  }
  return null;
}

export class MissingAppException extends Error {
  conflict: MissingAppConflict;
  constructor(conflict: MissingAppConflict) {
    super(conflict.message);
    this.conflict = conflict;
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      redirect: "manual",
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
      ...init,
    });
  } catch (err) {
    // Network error / CORS-blocked redirect when server switched or died -> trigger automatic failover reload
    void triggerFailoverReload();
    throw err;
  }

  if (res.type === "opaqueredirect" || res.status === 302 || res.status === 307 || res.status === 503) {
    void triggerFailoverReload();
    throw new Error("Server switched or temporarily unavailable — reconnecting to active HomeHub…");
  }

  if (res.status === 409) {
    const body = await res.json();
    if (body?.error === "missing_app") {
      throw new MissingAppException(body as MissingAppConflict);
    }
  }

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) {
        message = typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail);
      }
    } catch {
      // ignore non-json error body
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

export function artworkUrl(path: string | null | undefined, size = "w342"): string | null {
  if (!path) return null;
  const clean = path.replace(/^\/+/, "");
  return `/api/catalog/artwork/${size}/${clean}`;
}

export function lanQrUrl(targetUrl: string): string {
  return `/api/lan-qr?url=${encodeURIComponent(targetUrl)}`;
}

export const api = {
  getDevices: () =>
    requestJson<{
      devices: AppleTVDevice[];
      statuses: Record<string, DeviceStatus>;
      active_device_id: string | null;
      controller_counts?: Record<string, number>;
    }>("/api/devices"),

  scanDevices: (hosts?: string[]) =>
    requestJson<{ discovered: AppleTVDevice[]; statuses: Record<string, DeviceStatus> }>(
      "/api/devices/scan",
      {
        method: "POST",
        body: JSON.stringify(hosts && hosts.length > 0 ? { hosts } : {}),
      }
    ),

  startPairing: (deviceId: string) =>
    requestJson<PairingSession>(`/api/devices/${encodeURIComponent(deviceId)}/pair/start`, {
      method: "POST",
    }),

  finishPairing: (deviceId: string, sessionId: string, pin: string) =>
    requestJson<{ device: AppleTVDevice; status: DeviceStatus; apps: InstalledApp[] }>(
      `/api/devices/${encodeURIComponent(deviceId)}/pair/finish`,
      {
        method: "POST",
        body: JSON.stringify({ session_id: sessionId, pin }),
      }
    ),

  cancelPairing: (deviceId: string, sessionId: string) =>
    requestJson<{ ok: boolean }>(`/api/devices/${encodeURIComponent(deviceId)}/pair/cancel`, {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId }),
    }),

  activateDevice: (deviceId: string) =>
    requestJson<{ ok: boolean; active_device_id: string }>(
      `/api/devices/${encodeURIComponent(deviceId)}/activate`,
      { method: "POST" }
    ),

  renameDevice: (deviceId: string, name: string) =>
    requestJson<{ ok: boolean; device: AppleTVDevice }>(
      `/api/devices/${encodeURIComponent(deviceId)}`,
      { method: "PATCH", body: JSON.stringify({ name }) }
    ),

  removeDevice: (deviceId: string) =>
    requestJson<{ ok: boolean }>(`/api/devices/${encodeURIComponent(deviceId)}`, {
      method: "DELETE",
    }),

  reconnectDevice: (deviceId: string) =>
    requestJson<{ status: DeviceStatus }>(
      `/api/devices/${encodeURIComponent(deviceId)}/reconnect`,
      { method: "POST" }
    ),

  getDeviceApps: (deviceId: string) =>
    requestJson<{ device_id: string; supports_apps: boolean; apps: InstalledApp[] }>(
      `/api/devices/${encodeURIComponent(deviceId)}/apps`
    ),

  rescanDeviceApps: (deviceId: string) =>
    requestJson<{ device_id: string; apps: InstalledApp[]; providers: ProviderSummary[] }>(
      `/api/devices/${encodeURIComponent(deviceId)}/apps/rescan`,
      { method: "POST" }
    ),

  sendButton: (deviceId: string, button: string, action: "tap" | "double_tap" | "hold" = "tap") =>
    requestJson<{ ok: boolean; status: DeviceStatus }>(
      `/api/remote/${encodeURIComponent(deviceId)}/button`,
      { method: "POST", body: JSON.stringify({ button, action }) }
    ),

  sendSwipe: (deviceId: string, dx: number, dy: number, durationMs = 150) =>
    requestJson<{ ok: boolean }>(`/api/remote/${encodeURIComponent(deviceId)}/swipe`, {
      method: "POST",
      body: JSON.stringify({ swipe_dx: dx, swipe_dy: dy, duration_ms: durationMs }),
    }),

  setVolume: (deviceId: string, level: number) =>
    requestJson<{ ok: boolean; status: DeviceStatus }>(
      `/api/remote/${encodeURIComponent(deviceId)}/volume`,
      { method: "POST", body: JSON.stringify({ level }) }
    ),

  sendText: (deviceId: string, text: string, mode: "set" | "append" | "clear" = "set") =>
    requestJson<{ ok: boolean; status: DeviceStatus }>(
      `/api/remote/${encodeURIComponent(deviceId)}/text`,
      { method: "POST", body: JSON.stringify({ text, mode }) }
    ),

  launchTargetDirect: (deviceId: string, target: string) =>
    requestJson<{ ok: boolean; status: DeviceStatus }>(
      `/api/remote/${encodeURIComponent(deviceId)}/launch`,
      { method: "POST", body: JSON.stringify({ target }) }
    ),

  getProvidersMatrix: () =>
    requestJson<{ providers: ProviderSummary[]; devices: AppleTVDevice[] }>("/api/providers"),

  toggleProvider: (providerId: string, enabled: boolean) =>
    requestJson<{ providers: ProviderSummary[]; devices: AppleTVDevice[] }>(
      `/api/providers/${encodeURIComponent(providerId)}`,
      { method: "PUT", body: JSON.stringify({ enabled }) }
    ),

  openAppStore: (deviceId: string, providerId: string) =>
    requestJson<{ ok: boolean; launched: string }>("/api/providers/open-app-store", {
      method: "POST",
      body: JSON.stringify({ device_id: deviceId, provider_id: providerId }),
    }),

  launchStream: (payload: {
    device_id: string;
    provider_id: string;
    media_id?: string;
    title?: string;
    subtitle?: string;
    media_type?: string;
    season_number?: number;
    episode_number?: number;
    youtube_video_id?: string;
    skip_app_check?: boolean;
  }) =>
    requestJson<{
      ok: boolean;
      device_id: string;
      device_name: string;
      provider_id: string;
      provider_name: string;
      launch_target: string;
      launch_method: string;
      fallback_search_text: string;
      status: DeviceStatus;
    }>("/api/providers/launch", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  testDeepLink: (payload: {
    device_id: string;
    target_url: string;
    save_provider_id?: string;
    save_media_id?: string;
    season_number?: number;
    episode_number?: number;
  }) =>
    requestJson<{ ok: boolean; launched: string; status: DeviceStatus }>(
      "/api/providers/deep-link-test",
      { method: "POST", body: JSON.stringify(payload) }
    ),

  browseCatalog: (params: {
    media_type: "movie" | "tv";
    query?: string;
    provider_id?: string;
    enabled_only?: boolean;
    genre?: string;
    content_rating?: string;
    rating_reason?: string;
    min_rating?: number;
    owned_only?: boolean;
    watchlist_only?: boolean;
    sort_by?: string;
    client_id?: string;
    limit?: number;
    offset?: number;
  }) => {
    const qs = new URLSearchParams();
    qs.set("media_type", params.media_type);
    if (params.query) qs.set("query", params.query);
    if (params.provider_id) qs.set("provider_id", params.provider_id);
    if (params.enabled_only !== undefined) qs.set("enabled_only", String(params.enabled_only));
    if (params.genre) qs.set("genre", params.genre);
    if (params.content_rating) qs.set("content_rating", params.content_rating);
    if (params.rating_reason) qs.set("rating_reason", params.rating_reason);
    if (params.min_rating) qs.set("min_rating", String(params.min_rating));
    if (params.owned_only) qs.set("owned_only", "true");
    if (params.watchlist_only) qs.set("watchlist_only", "true");
    if (params.sort_by) qs.set("sort_by", params.sort_by);
    if (params.client_id) qs.set("client_id", params.client_id);
    if (params.limit) qs.set("limit", String(params.limit));
    if (params.offset) qs.set("offset", String(params.offset));
    return requestJson<{
      total: number;
      items: MediaItem[];
      genres: string[];
      content_ratings: string[];
      rating_reasons: string[];
      facets?: CatalogFacets;
      stats: SyncStatus["catalog"];
      region: string;
      remote_fetched?: boolean;
    }>(`/api/catalog/browse?${qs.toString()}`);
  },

  regenerateRandomSort: (clientId: string) =>
    requestJson<{ ok: boolean; client_id: string; count: number }>("/api/catalog/random-sort", {
      method: "POST",
      body: JSON.stringify({ client_id: clientId }),
    }),

  releaseRandomSort: (clientId: string) =>
    requestJson<{ ok: boolean; client_id: string; released: number }>(
      `/api/catalog/random-sort?client_id=${encodeURIComponent(clientId)}`,
      { method: "DELETE" }
    ),

  pickDateNight: (payload: {
    media_type: "movie" | "tv";
    user1_interests: string;
    user2_interests: string;
    provider_id?: string;
    enabled_only?: boolean;
    genre?: string;
    content_rating?: string;
    rating_reason?: string;
    min_rating?: number;
    owned_only?: boolean;
    watchlist_only?: boolean;
    exclude_watched?: boolean;
    exclude_ids?: string[];
  }) =>
    requestJson<DateNightPickResult>("/api/catalog/date-night", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  getDateNightHistory: (mediaType?: "movie" | "tv", limit = 25) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (mediaType) qs.set("media_type", mediaType);
    return requestJson<{ items: DateNightHistoryEntry[] }>(
      `/api/catalog/date-night/history?${qs.toString()}`
    );
  },

  clearDateNightHistory: (mediaType?: "movie" | "tv") => {
    const qs = new URLSearchParams();
    if (mediaType) qs.set("media_type", mediaType);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<{ deleted: number }>(`/api/catalog/date-night/history${suffix}`, {
      method: "DELETE",
    });
  },

  removeDateNightHistoryItem: (mediaId: string) =>
    requestJson<{ deleted: number }>(
      `/api/catalog/date-night/history/${encodeURIComponent(mediaId)}`,
      { method: "DELETE" }
    ),

  unifiedSearch: (query: string, includeYoutube = true, includeTmdb = true) => {
    const qs = new URLSearchParams({
      query,
      include_youtube: String(includeYoutube),
      include_tmdb: String(includeTmdb),
    });
    return requestJson<{
      query: string;
      tmdb_configured: boolean;
      tmdb_error: string;
      media: MediaItem[];
      youtube: YouTubeVideo[];
      youtube_error: string;
    }>(`/api/catalog/search?${qs.toString()}`);
  },

  getMediaDetail: (mediaId: string) =>
    requestJson<{ item: MediaItem }>(`/api/catalog/media/${encodeURIComponent(mediaId)}`),

  getSeasonEpisodes: (mediaId: string, seasonNumber: number) =>
    requestJson<{ media_id: string; season_number: number; episodes: EpisodeItem[] }>(
      `/api/catalog/media/${encodeURIComponent(mediaId)}/season/${seasonNumber}`
    ),

  updateMediaFlags: (
    mediaId: string,
    flags: { owned_apple_library?: boolean; in_watchlist?: boolean }
  ) =>
    requestJson<{ item: MediaItem }>(`/api/catalog/media/${encodeURIComponent(mediaId)}/flags`, {
      method: "PATCH",
      body: JSON.stringify(flags),
    }),

  getHistory: () => requestJson<{ items: PlayHistoryItem[] }>("/api/catalog/history"),
  getSyncStatus: () => requestJson<SyncStatus>("/api/catalog/sync/status"),
  runSyncBatch: () => requestJson<SyncStatus>("/api/catalog/sync/run", { method: "POST" }),
  cacheWatchLinksBatch: (limit = 100) =>
    requestJson<{ titles_checked: number; links_saved: number; status: SyncStatus }>(
      `/api/catalog/sync/watch-links?limit=${limit}`,
      { method: "POST" }
    ),
  enrichAdvisoriesBatch: (limit = 100) =>
    requestJson<{ titles_checked: number; reasons_added: number; status: SyncStatus }>(
      `/api/catalog/sync/advisories?limit=${limit}`,
      { method: "POST" }
    ),
  setSyncPaused: (paused: boolean) =>
    requestJson<SyncStatus>("/api/catalog/sync/pause", {
      method: "POST",
      body: JSON.stringify({ paused }),
    }),

  getSettings: () => requestJson<SettingsSummary>("/api/settings"),
  getClusterStatus: () => requestJson<ClusterStatus>("/api/cluster/status"),
  handoffCluster: (targetPeer?: string) =>
    requestJson<{ ok: boolean; message: string; peer_url: string }>("/api/cluster/handoff", {
      method: "POST",
      body: targetPeer ? JSON.stringify({ target_peer: targetPeer }) : undefined,
    }),
  updateSettings: (payload: {
    tmdb_api_key?: string;
    watchmode_api_key?: string;
    dtdd_api_key?: string;
    watch_region?: string;
    sync_paused?: boolean;
    catalog_sort_by?: string;
  }) =>
    requestJson<SettingsSummary>("/api/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
};
