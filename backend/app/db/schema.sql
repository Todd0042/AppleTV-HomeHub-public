PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT 'Unknown Apple TV',
    raw_model TEXT NOT NULL DEFAULT '',
    os_name TEXT NOT NULL DEFAULT 'TvOS',
    os_version TEXT NOT NULL DEFAULT '',
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    paired INTEGER NOT NULL DEFAULT 0,
    paired_protocols_json TEXT NOT NULL DEFAULT '[]',
    is_active INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS device_apps (
    device_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    bundle_id TEXT NOT NULL,
    app_name TEXT NOT NULL,
    provider_id TEXT DEFAULT NULL,
    last_scanned_at TEXT NOT NULL,
    PRIMARY KEY (device_id, bundle_id)
);

CREATE INDEX IF NOT EXISTS idx_device_apps_provider
    ON device_apps(device_id, provider_id);

CREATE TABLE IF NOT EXISTS household_providers (
    provider_id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL DEFAULT 'auto',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS media_items (
    id TEXT PRIMARY KEY,
    tmdb_id INTEGER NOT NULL,
    media_type TEXT NOT NULL CHECK (media_type IN ('movie', 'tv')),
    title TEXT NOT NULL,
    original_title TEXT NOT NULL DEFAULT '',
    overview TEXT NOT NULL DEFAULT '',
    release_year INTEGER DEFAULT NULL,
    genres_json TEXT NOT NULL DEFAULT '[]',
    rating REAL NOT NULL DEFAULT 0.0,
    vote_count INTEGER NOT NULL DEFAULT 0,
    popularity REAL NOT NULL DEFAULT 0.0,
    runtime_minutes INTEGER DEFAULT NULL,
    number_of_seasons INTEGER DEFAULT NULL,
    poster_path TEXT DEFAULT NULL,
    backdrop_path TEXT DEFAULT NULL,
    content_rating TEXT NOT NULL DEFAULT '',
    rating_reasons_json TEXT NOT NULL DEFAULT '[]',
    imdb_id TEXT NOT NULL DEFAULT '',
    dtdd_checked_at TEXT NOT NULL DEFAULT '',
    watchmode_checked_at TEXT NOT NULL DEFAULT '',
    itunes_checked_at TEXT NOT NULL DEFAULT '',
    owned_apple_library INTEGER NOT NULL DEFAULT 0,
    in_watchlist INTEGER NOT NULL DEFAULT 0,
    last_synced_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_media_type_pop
    ON media_items(media_type, popularity DESC);
CREATE INDEX IF NOT EXISTS idx_media_type_rating
    ON media_items(media_type, rating DESC);
CREATE INDEX IF NOT EXISTS idx_media_owned
    ON media_items(owned_apple_library);

CREATE VIRTUAL TABLE IF NOT EXISTS media_fts USING fts5(
    media_id UNINDEXED,
    title,
    overview,
    genres
);

CREATE TABLE IF NOT EXISTS episodes (
    media_id TEXT NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
    season_number INTEGER NOT NULL,
    episode_number INTEGER NOT NULL,
    tmdb_episode_id INTEGER DEFAULT NULL,
    name TEXT NOT NULL,
    overview TEXT NOT NULL DEFAULT '',
    still_path TEXT DEFAULT NULL,
    runtime_minutes INTEGER DEFAULT NULL,
    air_date TEXT DEFAULT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (media_id, season_number, episode_number)
);

CREATE TABLE IF NOT EXISTS media_availability (
    media_id TEXT NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
    provider_id TEXT NOT NULL,
    region TEXT NOT NULL DEFAULT 'US',
    offer_type TEXT NOT NULL DEFAULT 'flatrate',
    tmdb_link TEXT DEFAULT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (media_id, provider_id, region, offer_type)
);

CREATE INDEX IF NOT EXISTS idx_availability_lookup
    ON media_availability(provider_id, region, media_id);

CREATE TABLE IF NOT EXISTS deep_link_cache (
    provider_id TEXT NOT NULL,
    media_id TEXT NOT NULL,
    season_number INTEGER NOT NULL DEFAULT 0,
    episode_number INTEGER NOT NULL DEFAULT 0,
    url TEXT NOT NULL,
    resolution_tier TEXT NOT NULL DEFAULT 'direct',
    verified INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (provider_id, media_id, season_number, episode_number)
);

CREATE TABLE IF NOT EXISTS play_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL,
    device_name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    media_id TEXT NOT NULL,
    title TEXT NOT NULL,
    subtitle TEXT NOT NULL DEFAULT '',
    provider_id TEXT NOT NULL,
    launch_url TEXT NOT NULL,
    launch_method TEXT NOT NULL,
    launched_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_play_history_recent
    ON play_history(launched_at DESC);

CREATE TABLE IF NOT EXISTS date_night_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    media_id TEXT NOT NULL UNIQUE REFERENCES media_items(id) ON DELETE CASCADE,
    media_type TEXT NOT NULL CHECK (media_type IN ('movie', 'tv')),
    user1_interests TEXT NOT NULL DEFAULT '',
    user2_interests TEXT NOT NULL DEFAULT '',
    match_tier TEXT NOT NULL DEFAULT 'random',
    matched_user1_json TEXT NOT NULL DEFAULT '[]',
    matched_user2_json TEXT NOT NULL DEFAULT '[]',
    rolled_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_date_night_history_recent
    ON date_night_history(media_type, rolled_at DESC);

CREATE TABLE IF NOT EXISTS random_sort_orders (
    client_id TEXT NOT NULL,
    media_id TEXT NOT NULL REFERENCES media_items(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    PRIMARY KEY (client_id, media_id)
);

CREATE INDEX IF NOT EXISTS idx_random_sort_client_pos
    ON random_sort_orders(client_id, position ASC);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
