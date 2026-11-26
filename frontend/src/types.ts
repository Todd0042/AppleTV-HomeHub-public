export type NavTab = "movies" | "tv" | "search" | "status" | "setup" | "remote";

export interface AppleTVDevice {
  id: string;
  name: string;
  address: string;
  model: string;
  raw_model: string;
  os_name: string;
  os_version: string;
  capabilities: string[];
  paired: boolean;
  paired_protocols: string[];
  is_active: boolean;
  created_at: string;
  last_seen_at: string;
}

export interface DeviceStatus {
  device_id: string;
  connected: boolean;
  power_state: string;
  device_state: string;
  app_name: string;
  app_bundle_id: string;
  title: string;
  series_name: string;
  season_number: number | null;
  episode_number: number | null;
  artist: string;
  album: string;
  position: number | null;
  total_time: number | null;
  volume: number | null;
  keyboard_focused: boolean;
  keyboard_text: string;
  artwork_data_url: string | null;
  last_error: string;
}

export interface InstalledApp {
  bundle_id: string;
  app_name: string;
  provider_id: string | null;
  last_scanned_at: string;
}

export interface ProviderSummary {
  id: string;
  name: string;
  short_label: string;
  accent_color: string;
  app_store_id: string;
  supports_free: boolean;
  supports_purchased: boolean;
  prefer_apple_tv_hub?: boolean;
  app_launch_only_on_web_url?: boolean;
  enabled: boolean;
  source: string;
  installed_on: { id: string; name: string }[];
  missing_on: { id: string; name: string }[];
}

export interface MediaProviderOffer {
  provider_id: string;
  name: string;
  short_label: string;
  accent_color: string;
  offer_type: string;
  tmdb_link: string | null;
  deep_link_url?: string | null;
  deep_link_tier?: string | null;
  via_apple_tv_hub?: boolean;
}

export interface MediaItem {
  id: string;
  tmdb_id: number;
  media_type: "movie" | "tv";
  title: string;
  original_title: string;
  overview: string;
  release_year: number | null;
  genres: string[];
  rating: number;
  vote_count: number;
  popularity: number;
  runtime_minutes: number | null;
  number_of_seasons: number | null;
  poster_path: string | null;
  backdrop_path: string | null;
  content_rating: string;
  rating_reasons: string[];
  owned_apple_library: boolean;
  in_watchlist: boolean;
  last_synced_at: string;
  providers: MediaProviderOffer[];
}

export interface FacetOption {
  value: string;
  label: string;
  count: number;
  exclude_count?: number;
  dot_color?: string;
  enabled?: boolean;
}

export interface CatalogFacets {
  providers: FacetOption[];
  genres: FacetOption[];
  content_ratings: FacetOption[];
  rating_ranges: FacetOption[];
  rating_reasons: FacetOption[];
  min_ratings: FacetOption[];
}

export interface DateNightHistoryEntry {
  media_id: string;
  media_type: "movie" | "tv";
  user1_interests: string;
  user2_interests: string;
  match_tier: "both" | "partial" | "single" | "random" | "none";
  matched_user1: string[];
  matched_user2: string[];
  watched: boolean;
  rolled_at: string;
  item: MediaItem;
}

export interface DateNightPickResult {
  item: MediaItem | null;
  match_tier: "both" | "partial" | "single" | "random" | "none";
  matched_user1: string[];
  matched_user2: string[];
  candidate_count: number;
  cycled: boolean;
  history?: DateNightHistoryEntry[];
}

export interface EpisodeItem {
  media_id: string;
  season_number: number;
  episode_number: number;
  tmdb_episode_id: number | null;
  name: string;
  overview: string;
  still_path: string | null;
  runtime_minutes: number | null;
  air_date: string | null;
}

export interface YouTubeVideo {
  video_id: string;
  title: string;
  channel: string;
  duration: string;
  views: string;
  thumbnail: string;
  deep_link_url: string;
}

export interface PlayHistoryItem {
  id: number;
  device_id: string;
  device_name: string;
  media_type: string;
  media_id: string;
  title: string;
  subtitle: string;
  provider_id: string;
  launch_url: string;
  launch_method: string;
  launched_at: string;
}

export interface MissingAppConflict {
  error: "missing_app";
  message: string;
  device_id: string;
  device_name: string;
  provider_id: string;
  provider_name: string;
  app_store_url: string;
}

export interface ServiceLimiterStats {
  name: string;
  current_rps: number;
  max_rps: number;
  concurrency: number;
  blocked_until: string;
  requests_total: number;
  rate_limits_hit: number;
  quota_limit?: number | null;
  quota_used?: number | null;
  quota_remaining?: number | null;
  reserve_credits?: number;
  background_allowed?: boolean;
}

export interface SyncStatus {
  running: boolean;
  paused: boolean;
  tmdb_configured: boolean;
  watchmode_configured?: boolean;
  dtdd_configured?: boolean;
  region: string;
  last_sync_at: string;
  last_error: string;
  rate_limited_until: string;
  movie_next_page: number;
  tv_next_page: number;
  items_synced_total: number;
  last_batch_count: number;
  request_interval_sec: number;
  batch_interval_sec: number;
  limiters?: Record<string, ServiceLimiterStats>;
  catalog: {
    movies: number;
    tv_shows: number;
    owned_apple: number;
    watchlist: number;
    dtdd_enriched?: number;
    watchmode_checked?: number;
    itunes_checked?: number;
    episodes: number;
    deep_links: number;
  };
  artwork_cache: {
    files: number;
    size_mb: number;
    max_mb: number;
  };
}

export interface ClusterPeerSummary {
  url: string;
  reachable: boolean;
  role: string;
  hostname: string;
  is_default: boolean;
  node_priority: number;
  primary_url: string;
}

export interface ClusterStatus {
  ok: boolean;
  app: string;
  instance_id?: string;
  role: "starting" | "active" | "standby" | "draining" | string;
  active: boolean;
  manual_standby: boolean;
  hostname: string;
  is_default: boolean;
  node_priority?: number;
  node_count?: number;
  primary_url: string;
  lan_urls: string[];
  cluster_enabled: boolean;
  peer_url: string;
  peer_reachable: boolean;
  peer_role: string;
  peer_hostname: string;
  peer_primary_url: string;
  peer_urls: string[];
  peers?: ClusterPeerSummary[];
  lan_witness_ok: boolean;
  lan_witness_target: string;
  last_failover_reason: string;
  last_sync_at?: string;
  writer_host?: string;
  writer_epoch_ms?: number;
  mdns_alias?: string;
  mdns_alias_active?: boolean;
  failover_rank_delay_sec?: number;
  can_handoff?: boolean;
}

export interface SettingsSummary {
  has_tmdb_key: boolean;
  tmdb_key_masked: string;
  has_watchmode_key: boolean;
  watchmode_key_masked: string;
  has_dtdd_key?: boolean;
  dtdd_key_masked?: string;
  watch_region: string;
  sync_paused: boolean;
  catalog_sort_by?: string;
  mock_mode: boolean;
  port: number;
  lan_urls: string[];
  qr_available?: boolean;
  data_dir: string;
  cluster?: ClusterStatus;
}

export interface PairingSession {
  session_id: string;
  device_id: string;
  device_name: string;
  protocol: string;
  device_provides_pin: boolean;
  step_index: number;
  total_steps: number;
}
