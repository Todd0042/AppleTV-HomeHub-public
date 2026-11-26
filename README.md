<p align="center">
  <a href="https://ko-fi.com/todd0042">
    <img src="https://raw.githubusercontent.com/Todd0042/creator-assets/main/banners/todd_creator_banner_v1.0.png" alt="Support Todd on Ko-fi" width="100%" />
  </a>
</p>

---

# 📺 AppleTV-HomeHub

[![Version: 0.2.0](https://img.shields.io/badge/Version-0.2.0-ff2a85.svg)]()
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-00f0ff.svg)](LICENSE)
[![Platform: CachyOS Linux & LAN Web App](https://img.shields.io/badge/Platform-CachyOS%20Linux%20%7C%20LAN%20Web-1793d1.svg)]()
[![Backend: Python + FastAPI + pyatv](https://img.shields.io/badge/Backend-FastAPI%20%2B%20pyatv-009688.svg)]()
[![Frontend: React + TypeScript + Tailwind](https://img.shields.io/badge/Frontend-React%20%2B%20TypeScript-61dafb.svg)]()
[![Support on Ko-fi](https://img.shields.io/badge/Ko--fi-Support%20Creator-F16061?style=flat&logo=ko-fi&logoColor=white)](https://ko-fi.com/todd0042)

> **A strictly local-network home hub hosted on CachyOS Linux for discovering, controlling, browsing media for, and deep-link launching streams across every Apple TV in your house—zero cloud control, open to family devices on your LAN.**

---

## 📖 Table of Contents

* **Part 1 — Overview & Quick Start**
  * [📺 What Is AppleTV-HomeHub?](#-what-is-appletv-homehub)
  * [🔄 How It Works in 4 Steps](#-how-it-works-in-4-steps)
  * [✨ Highlights at a Glance](#-highlights-at-a-glance)
  * [🚀 Quick Download & Installation](#-quick-download--installation)
* **Part 2 — Technical Documentation & Architecture Reference**
  * [1. Architecture, Active/Standby HA Failover & LAN Security](#1-architecture-activestandby-ha-failover--lan-security) — [`main.py`](backend/app/main.py), [`cluster.py`](backend/app/cluster.py), [`security.py`](backend/app/security.py), [`state.py`](backend/app/state.py)
  * [2. Apple TV Discovery, Pairing & Control](#2-apple-tv-discovery-pairing--control) — [`pyatv_adapter.py`](backend/app/atv/pyatv_adapter.py), [`manager.py`](backend/app/atv/manager.py), [`mock_adapter.py`](backend/app/atv/mock_adapter.py)
  * [3. Streaming Providers & Deep-Link Engine](#3-streaming-providers--deep-link-engine) — [`registry.py`](backend/app/providers/registry.py), [`deeplinks.py`](backend/app/providers/deeplinks.py)
  * [4. Progressive Catalog DB, Artwork Cache & Search](#4-progressive-catalog-db-artwork-cache--search) — [`schema.sql`](backend/app/db/schema.sql), [`repository.py`](backend/app/db/repository.py), [`sync_worker.py`](backend/app/catalog/sync_worker.py), [`date_night.py`](backend/app/catalog/date_night.py)
  * [5. Web UI, Pinned Remote & Touchpad Mapping](#5-web-ui-pinned-remote--touchpad-mapping) — [`App.tsx`](frontend/src/App.tsx), [`RemotePanel.tsx`](frontend/src/components/RemotePanel.tsx), [`DateNightPanel.tsx`](frontend/src/components/DateNightPanel.tsx), [`SelectDropdown.tsx`](frontend/src/components/ui/SelectDropdown.tsx), [`useTouchpad.ts`](frontend/src/hooks/useTouchpad.ts)
  * [6. Configuration & Environment Variables](#6-configuration--environment-variables) — [`config.py`](backend/app/config.py)
  * [7. Repository Structure](#7-repository-structure)
  * [8. Testing](#8-testing) — [`test_homehub_e2e.py`](tests/e2e/test_homehub_e2e.py)
  * [9. Ethics, Provenance & Licensing](#9-ethics-provenance--licensing) — [`LICENSE`](LICENSE)

---

# Part 1 — Overview & Quick Start

## 📺 What Is AppleTV-HomeHub?

**AppleTV-HomeHub** replaces lost or broken Apple TV remotes across your entire house with a unified, dark-first local web application. Run it on your CachyOS desktop or laptop and control any household Apple TV from a desktop browser or a phone on your home Wi-Fi—no native mobile app required.

1. **Top Device Selector & Live Status**: Switch which Apple TV you're steering from a custom themed dropdown in the top bar, or open **Live Status** to see power state, active app, playback progress, and volume across every TV at once.
2. **Always-Available Remote**: Pinned permanently on the right-hand side on desktops/laptops (never overlapping floating windows) and presented as a dedicated bottom-tab **Remote** on phones, complete with laptop touchpad gesture mapping and TV keyboard input.
3. **Progressive Local Media Catalog & Deep-Link Launcher**: Slowly builds a local SQLite + FTS5 catalog (and local disk poster cache) for your household's 11 streaming services—powering instant **Browse Movies**, **Browse TV Shows** (with Season/Episode drill-down), a **Date Night** dual-interest random matcher for picking something new together, **YouTube Search**, **Owned on Apple TV** tagging, and direct stream launching with per-device missing-app guardrails.

---

## 🔄 How It Works in 4 Steps

1. **Scan & Pair on LAN**: Open **Setup**, click **Scan Network** to find your Apple TVs via Avahi/mDNS (or static IP), and pair each device with its on-screen 4-digit PIN.
2. **Sync Installed Apps & Providers**: HomeHub inspects installed apps on each Apple TV, builds your household's active subset of the **11 supported providers**, and lets you toggle additional services manually.
3. **Browse or Search**: Search YouTube videos immediately with zero keys, or add a free **TMDB API key** in Setup to sync **Browse Movies** and **Browse TV Shows** gently into your local SQLite catalog.
4. **Launch on Any TV**: Click Play on any movie, episode, or YouTube video. If the target Apple TV lacks that app, HomeHub pops a reminder to install and sign in—complete with a 1-click **Open App Store on [Device]** button and **Re-scan & Retry**.

---

## ✨ Highlights at a Glance

* **🔒 Strictly LAN-Only (No Cloud Remote Exposure)**: Rejects non-RFC1918/non-LAN client IPs and blocks DNS-rebinding `Host`/`Origin` headers while remaining open on your home Wi-Fi so any family member's phone works effortlessly.
* **📺 11 Focused Household Providers**: First-class support for **Netflix**, **YouTube**, **Tubi**, **Apple TV** (TV+ & Purchased Library), **Hulu**, **Disney+**, **Starz**, **Paramount+**, **Pluto TV**, **Peacock**, and **Prime Video**—plus quick launch tiles in the Remote for installed video streaming apps.
* **⚠️ Per-Device Missing-App Guardrails**: Automatically detects when one Apple TV has an app another room doesn't, warns you before a dead-end launch, opens the tvOS App Store directly on that Apple TV, or lets you switch to a room that already has it installed.
* **🗃️ High-Throughput Adaptive SQLite + Artwork Cache**: Runs 4 independent background workers (TMDB up to `35 req/s` / `12×` concurrency across up to `500` discover pages, Watchmode header-driven monthly quota caching with an interactive credit reserve, DoesTheDogDie adaptive AIMD concurrency, and Apple iTunes paced to `~19/min`) with instant `429 Retry-After` backoff, FTS5 instant local search, and a `750 MB` local disk poster cache.
* **🖱️ Laptop Touchpad & Keyboard Bridge**: Two-finger smooth trackpad scrolling and optional Pointer-Lock clickpad gliding translate to Apple TV swipes on laptops (cleanly staying out of the way on desktops without touchpads), plus direct text entry for TV search and login fields.
* **🔁 Scalable N-Node (1 to Infinite) Active/Standby HA & Standalone Home Screen App**: Run a single standalone server out of the box—or cluster `2`, `3`, or **any number (`1..N`) of Linux machines** sharing one peer list and per-node priority ranks (`HOMEHUB_NODE_PRIORITY`). Standby nodes transparently redirect traffic (`302`/`307`) to whichever host is currently active, stagger automatic failover cleanly via priority rank + router-gateway **LAN Witness** (blocking split-brain and false failovers), support targeted **Hand Off Here** to any chosen peer, replicate SQLite snapshots across all standbys, publish floating `homehub.local`, and install on iOS/Android via **Add to Home Screen**.
* **🎨 100% Custom Themed Controls**: Zero raw unstyled browser `<select>` popovers—every dropdown across the app uses an accessible dark-glass popover with status indicators and keyboard navigation.

---

## 🚀 Quick Download & Installation

### CachyOS / Arch Linux Setup

```bash
# 1. Clone the repository
git clone https://github.com/Todd0042/AppleTV-HomeHub-public-public.git
cd AppleTV-HomeHub

# 2. Create Python 3.12 environment and install backend dependencies
uv python pin 3.12
uv sync

# 3. Build the production React frontend
cd frontend
npm install
npm run build
cd ..

# 4. Run persistently as a user systemd service (installs, enables & starts)
./start.sh

# Convenience lifecycle helpers in the project root
./restart.sh
./stop.sh
./sync-db.sh status   # Check cross-machine DB sync (optional HOMEHUB_SYNC_PEER)
```

Open `http://localhost:8484` locally—or `http://<your-lan-ip>:8484` from any phone or laptop on your home Wi-Fi (or scan the QR code under **Setup → LAN Access URLs, Phone QR & Deep-Link Tester** when `qrencode` is installed).

### Optional: Setup Templates, `1..N` Multi-Server HA & Service Notes

Ready-to-copy templates live under [`examples/`](examples/README.md):
* [`examples/single-node.env.example`](examples/single-node.env.example) — Minimal single-server configuration (starts with zero API keys or SSH setup).
* [`examples/multi-node-cluster.env.example`](examples/multi-node-cluster.env.example) — `2..N` multi-instance HA cluster & DB replication configuration.

Copy your chosen template to `~/.config/appletv-homehub/sync.env` (`chmod 600`)—never commit populated `.env`, `sync.env`, `pyatv_storage.conf`, or `homehub.db` files. When clustering multiple machines (`2`, `3`, or `N` instances), assign each machine a distinct `HOMEHUB_NODE_PRIORITY` (e.g., `10`, `20`, `30`) and list all hosts in `HOMEHUB_SYNC_PEERS` (or `HOMEHUB_CLUSTER_PEERS`); self hostnames/URLs are skipped automatically so every server can share the exact same peer list. [`backend/app/cluster.py`](backend/app/cluster.py) keeps one machine **Active** (SQLite, `pyatv`, catalog sync, floating `homehub.local`) while all remaining standbys redirect traffic (`302`/`307`), verify the router gateway before staggered failover promotion, and mirror `homehub.db`, `pyatv_storage.conf`, and `artwork_cache/` safely via [`deploy/sync_db.py`](deploy/sync_db.py). Use `./start.sh --takeover` or **Hand Off to Peer** / **Hand Off Here** in **Setup** anytime.

```bash
# Enable Avahi mDNS discovery, qrencode, firewall rule, and lingering
sudo pacman -S --needed qrencode
sudo systemctl enable --now avahi-daemon
sudo ufw allow 8484/tcp
sudo loginctl enable-linger "$USER"

# Manual foreground run (for development only)
.venv/bin/python -m backend.app.main
```

> **Tip for Generating a TMDB API Key**: When registering a personal API key on `themoviedb.org`, enter `http://localhost:8484` or `https://github.com/Todd0042/AppleTV-HomeHub-public` in the **Application URL** field. HomeHub starts and runs YouTube search, remote control, and Live Status with zero keys until you paste your key into **Setup**.

---

# Part 2 — Technical Documentation & Architecture Reference

> *The sections below are a code-verified engineering reference for this repository as it stands.*

---

## 1. Architecture, Active/Standby HA Failover & LAN Security

* **Application Container & Entrypoint** ([`main.py`](backend/app/main.py), [`cluster.py`](backend/app/cluster.py), [`state.py`](backend/app/state.py), [`config.py`](backend/app/config.py)): FastAPI + Uvicorn server hosting REST endpoints (`/api/*`), real-time WebSocket hub (`/ws`), local disk artwork proxy, and the compiled static React SPA (`frontend/dist/`, including `manifest.json` and Home Screen PWA icons for borderless fullscreen mobile usage).
* **Scalable N-Node (1 to ∞) Active/Standby Failover Controller** ([`cluster.py`](backend/app/cluster.py), [`main.py`](backend/app/main.py), [`sync_db.py`](deploy/sync_db.py)):
  * **Role State Machine & Zero-Config Standalone**: Defaults to standalone `active` mode with 0 peers, or runs in-process across `2..N` nodes as one `active` host (opening SQLite, `pyatv`, catalog sync, and floating `homehub.local` via `avahi-publish -a -R`) and `N - 1` lightweight `standby` hosts (zero DB write handles or `pyatv` sockets). Writes live PID-verified `role.json`.
  * **Standby Redirector & Unavailable Fallback**: `StandbyFailoverMiddleware` probes all peers concurrently, redirects `GET` (`302`) and mutating API calls (`307`) strictly to the verified LAN `primary_url` of whichever node is currently active (sanitizing protocol-relative paths to block open redirects), or returns a dark-themed auto-retrying `503 Service Unavailable` page / JSON listing cluster hosts when no server is active.
  * **LAN Witness, Priority Rank Stagger & Targeted Handoff**: Before any standby promotes after `failover_miss_threshold` missed heartbeats (`15s`), it verifies reachability to the local router default gateway (`/proc/net/route`). Live standbys order themselves by `node_priority` (`Rank 0, 1, 2, …`), staggering promotion (`failover_rank_delay_sec × rank`) so only Rank `0` promotes while higher-numbered standbys stay calm and avoid split-brain. Active nodes self-fence on LAN loss, deterministic `(node_priority, hostname, primary_url)` resolves any split-brain tie, and `POST /api/cluster/handoff` supports optional targeted handoff (`target_peer`) to any healthy standby.
  * **Seamless Browser Recovery & Fan-Out Sync**: [`deploy/sync_db.py`](deploy/sync_db.py) fans atomic `.backup()` SQLite snapshots out across all configured `HOMEHUB_SYNC_PEERS` (skipping offline peers gracefully and pulling from the highest `writer_epoch_ms` peer), keeps 3 rotating pre-overwrite backups, and [`client.ts`](frontend/src/api/client.ts) + [`useWebSocket.ts`](frontend/src/hooks/useWebSocket.ts) migrate open browser tabs automatically across nodes.
* **LAN-Only & DNS-Rebinding Middleware** ([`security.py`](backend/app/security.py)):
  * **`is_lan_ip()`**: Permits only loopback (`127.0.0.1`, `::1`), RFC 1918 private (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), and link-local (`169.254.0.0/16`, `fe80::/10`) clients; returns HTTP `403` for external IPs without trusting `X-Forwarded-For`.
  * **`is_allowed_host()`**: Validates `Host` headers and mutating-request `Origin` headers (plus WebSocket `Origin` checks in [`ws.py`](backend/app/api/ws.py)) against private IPs, `localhost`, machine hostname, and `.local` domains to prevent DNS-rebinding attacks.
* **Credential Hygiene** ([`settings.py`](backend/app/api/settings.py), [`pyatv_adapter.py`](backend/app/atv/pyatv_adapter.py)): `pyatv` pairing storage is saved with `0o600` file permissions; TMDB and Watchmode API keys are stored locally in SQLite and returned strictly masked (`••••••••1234`) over HTTP.

---

## 2. Apple TV Discovery, Pairing & Control

* **Adapter Abstraction** ([`adapter.py`](backend/app/atv/adapter.py), [`models.py`](backend/app/atv/models.py)): Defines `AppleTVAdapter` with two implementations:
  * **`RealPyATVAdapter`** ([`pyatv_adapter.py`](backend/app/atv/pyatv_adapter.py)): Uses `pyatv 0.18+` with Avahi (`avahi-browse`) candidate discovery across `_companion-link._tcp`, `_appletv-v2._tcp`, and `_airplay._tcp` combined with `pyatv.scan(hosts=...)` (filtering out non-Apple AirPlay TVs unless explicitly queried by IP), `FileStorage` persistence, multi-protocol pairing, `PushUpdater` / `Power` / `Audio` / `Keyboard` listeners, `TouchGestures.swipe` (with D-pad fallback), and standard volume controls.
  * **`MockAppleTVAdapter`** ([`mock_adapter.py`](backend/app/atv/mock_adapter.py)): Deterministic simulated household (Living Room Apple TV 4K, Bedroom Apple TV HD missing select apps, Den Apple TV 3rd Gen legacy DMAP) for offline UI development and Playwright E2E testing.
* **Persistent Connection Pool** ([`manager.py`](backend/app/atv/manager.py)): Maintains persistent Apple TV connections, auto-reconnects dropped devices every 15 seconds, broadcasts status updates to [`WebSocketHub`](backend/app/atv/manager.py), and syncs installed app inventories.

| Apple TV Hardware Generation | Protocols | Supported Capabilities |
| :--- | :--- | :--- |
| **Apple TV HD / 4K (1st–3rd Gen)** | Companion + AirPlay + RAOP | Remote D-pad, Touchpad swipe, Installed Apps (`app_list`), Deep Links, Keyboard Bridge, Now Playing + Artwork, Power, Volume |
| **Apple TV (3rd Gen Legacy)** | DMAP + AirPlay | Remote D-pad, Play/Pause, Power, Volume, AirPlay Status (no App Store / app list) |

---

## 3. Streaming Providers & Deep-Link Engine

* **Declarative Provider Registry** ([`registry.py`](backend/app/providers/registry.py)): Central definition of the 11 supported providers, tvOS bundle ID aliases, display-name fallback matching, TMDB provider IDs, Watchmode source IDs, App Store IDs, and per-provider Apple TV hub routing flags (`prefer_apple_tv_hub`, `app_launch_only_on_web_url`).
* **Smart 3-Tier Deep-Link & Apple TV Hub Launcher** ([`deeplinks.py`](backend/app/providers/deeplinks.py), [`providers.py`](backend/app/api/providers.py)):
  1. **Preflight App Check**: Verifies the target streaming provider is installed on the selected Apple TV (even for Apple TV hub-routed apps); returns HTTP `409` (`MissingAppError`) if absent, prompting installation with an App Store launch shortcut (`itms-apps://apps.apple.com/us/app/id...`).
  2. **Direct Links & Apple TV Hub Routing**:
     * Direct-working apps (**Disney+**, **Prime Video**, **Tubi**, **Pluto TV**, **YouTube**, **Apple TV**) launch cached Watchmode URLs, `youtube://watch?v=...`, or iTunes links directly (**`Direct`** badge), while filtering out bare homepage URLs such as root `https://tv.apple.com/`.
     * Providers integrated with the tvOS Apple TV app whose Watchmode web links only open their app home screen (**Peacock**, **Paramount+**, **Starz**, **Hulu**) default to launching their cached/iTunes **Apple TV app** page (`apple_tv_hub` tier, badged **`Via Apple TV`**) unless a paid/verified native deep link (`watchmode_direct` / `manual_verified`) is cached.
  3. **Graceful App-Launch Fallback & Keyboard Bridge**: For **Netflix** when only a `watchmode_web_url` is available (`app_launch_only_on_web_url`) or any title without a deep link, launches the app by bundle ID cleanly and returns `fallback_search_text` so the UI offers a 1-click **"Type Title on TV"** button via Companion keyboard input.

| Provider ID | Display Name | Bundle ID(s) Matched | TMDB IDs | Default Launch Behavior | Free / Library Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `netflix` | Netflix | `com.netflix.Netflix` | `8, 1796` | App + Keyboard on `web_url` | Subscription (direct if `nflx://` cached) |
| `youtube` | YouTube | `com.google.ios.youtube` | — | Direct (`youtube://`) | Zero-key direct search & deep link |
| `tubi` | Tubi | `com.tubi.tubitv`, `com.adrise.tubitv` | `73` | Direct URL | Free / Ad-supported |
| `apple_tv` | Apple TV | `com.apple.TVWatchList`, `com.apple.TVShows`, `com.apple.TVMovies` | `350, 2` | Direct (`tv.apple.com`) | Apple TV+ & user-tagged **Owned on Apple TV** titles |
| `hulu` | Hulu | `com.hulu.plus` | `15` | **Apple TV Hub** (`Via Apple TV`) | Subscription |
| `disney_plus` | Disney+ | `com.disney.disneyplus` | `337` | Direct URL | Subscription |
| `starz` | Starz | `com.starz.starzplay`, `com.starz.Starz`, `com.starz.encore` | `43, 1855` | **Apple TV Hub** (`Via Apple TV`) | Subscription |
| `paramount_plus` | Paramount+ | `com.cbsvideo.app`, `com.cbs.app`, `com.cbs.ott`, `com.viacom.paramountplus` | `531, 1853, 582` | **Apple TV Hub** (`Via Apple TV`) | Subscription |
| `pluto_tv` | Pluto TV | `tv.pluto.ios`, `tv.pluto.PlutoTV` | `300` | Direct URL | Free / Ad-supported |
| `peacock` | Peacock | `com.peacocktv.peacock`, `com.nbcuni.peacock` | `386, 387` | **Apple TV Hub** (`Via Apple TV`) | Subscription |
| `prime_video` | Prime Video | `com.amazon.aiv.AIVApp`, `com.amazon.AmazonVideo` | `9, 10, 119, 2100` | Direct URL | Subscription / Buy |

---

## 4. Progressive Catalog DB, Artwork Cache & Search

* **SQLite + FTS5 Schema & Dynamic Facets** ([`schema.sql`](backend/app/db/schema.sql), [`repository.py`](backend/app/db/repository.py)): Local WAL-mode database storing `devices`, `device_apps`, `household_providers`, `media_items` (including US MPAA/TV content ratings and normalized content advisory reasons), `media_fts` (FTS5 instant search), `episodes`, `media_availability` (region-scoped, defaulting to `US`), `deep_link_cache`, `play_history`, and `app_settings`. `get_catalog_facets()` computes available providers, genres, ratings, rating ranges, rating reasons, and star thresholds directly from discovered rows in `homehub.db`.
* **Parallel Max-Allowed Background Sync Engine, Missing-Search Full Hydration & Adaptive Rate Limiters** ([`sync_worker.py`](backend/app/catalog/sync_worker.py), [`rate_limiter.py`](backend/app/catalog/rate_limiter.py), [`tmdb.py`](backend/app/catalog/tmdb.py), [`dtdd.py`](backend/app/catalog/dtdd.py), [`itunes.py`](backend/app/catalog/itunes.py), [`catalog.py`](backend/app/api/catalog.py)): Runs 4 independent async background loops right up to each upstream's official ceiling using token-bucket + AIMD `429 Retry-After` limiters and serialized SQLite writes:
  * **TMDB**: up to `35 req/s` with `12×` concurrency across up to `500` discover pages (`10,000` movies + `10,000` TV shows), `10` pages/batch with `10s` catch-up pacing and `30m` idle refresh.
  * **Watchmode**: up to `10 req/s` (`4×` concurrency, `100` titles/batch), parsing live `X-Account-Quota` / `X-Account-Quota-Used` / `X-RateLimit-Remaining` headers and automatically pausing background spend when remaining monthly credits hit the `40`-credit interactive reserve.
  * **DoesTheDogDie**: up to `6 req/s` (`4×` concurrency, `100` titles/batch) with automatic AIMD RPS halving on any HTTP `429 Retry-After`, merging community advisories (`Nudity`, `Sexual Content`, `Violence`, `Language`, `Substance Use`, `Horror / Intense`, `Gambling`).
  * **Apple iTunes Search**: paced to `0.31 req/s` (`~18.6/min`, matching Apple's `~20 calls/min` ceiling) to pre-cache Apple TV Hub deep links for Apple TV / Hulu / Peacock / Paramount+ / Starz titles.
  * Missing-search queries from **Browse Movies**, **Browse TV Shows**, or **Search & YouTube** continue to run [`hydrate_item_fully()`](backend/app/catalog/sync_worker.py) immediately into SQLite.
* **Zero-Key YouTube & Local Artwork Cache** ([`youtube.py`](backend/app/catalog/youtube.py), [`artwork.py`](backend/app/catalog/artwork.py), [`catalog.py`](backend/app/api/catalog.py)): Parses `ytInitialData` from YouTube search without an API key; caches TMDB posters, backdrops, and episode stills concurrently under `artwork_cache/` with path-traversal protection and bounded disk eviction (`750 MB` default).
* **Date Night Two-Person Interest Matcher, Offline Thesaurus & Shared History** ([`date_night.py`](backend/app/catalog/date_night.py), [`thesaurus.py`](backend/app/catalog/thesaurus.py), [`thesaurus_en.tsv.gz`](backend/app/catalog/data/thesaurus_en.tsv.gz), [`schema.sql`](backend/app/db/schema.sql), [`repository.py`](backend/app/db/repository.py), [`catalog.py`](backend/app/api/catalog.py)): `POST /api/catalog/date-night` parses both partners' free-text interests, combines cinema aliases and decade ranges (`80s`/`90s`) with a cloned offline `114,975`-headword English thesaurus (`WordNet 2.1` / LibreOffice `MyThes` index + morphological stem/suffix matching), filters strictly within the active Browse view (`movie` or `tv`) and active filter set, excludes previously launched `play_history` titles when **Unwatched Only (Something New)** is enabled, picks randomly inside the highest mutual-overlap tier, records the roll in SQLite (`date_night_history`) alongside live **Watched** & **Watchlist** flags (`GET/DELETE /api/catalog/date-night/history`), and hydrates the selected title on return.

---

## 5. Web UI, Pinned Remote & Touchpad Mapping

* **Main Shell & Responsive Layout** ([`App.tsx`](frontend/src/App.tsx), [`TopBar.tsx`](frontend/src/components/TopBar.tsx)):
  * **Desktop / Laptop (`>= 1024px`)**: Top bar with Active Apple TV dropdown, navigation tabs (`Browse Movies`, `Browse TV Shows`, `Search & YouTube`, `Live Status`, `Setup`), and a permanently **pinned right-hand Remote sidebar** (no draggable floating windows)—video detail cards and missing-app reminders open inside the left workspace pane so the **Remote remains visible and interactive on the right** at all times.
  * **Mobile (`< 1024px`)**: Compact top header and fixed 5-tab bottom navigation placing **Remote** front-and-center alongside Movies, TV Shows, Search, and Status.
* **Custom Themed Dropdowns, DB-Driven Filter Facets, Date Night Picker, 50-Per-Page Windowed Pagination & Persistent Sorting** ([`SelectDropdown.tsx`](frontend/src/components/ui/SelectDropdown.tsx), [`DateNightPanel.tsx`](frontend/src/components/DateNightPanel.tsx), [`CatalogBrowsePage.tsx`](frontend/src/pages/CatalogBrowsePage.tsx)): All selectors (active Apple TV switcher, provider/genre/content-rating/rating-reason/stars/sort filters, TV season picker, watch region, deep-link tester) use custom accessible dark-glass popovers with zero native browser `<select>` elements. Browse filter dropdowns are driven dynamically from discovered SQLite rows (`res.facets`) with live match counts so unavailable factors (such as `0`-match reasons) never appear. Opening **Date Night** displays two preference inputs (persisted locally in `localStorage`), an **Unwatched Only (Something New)** toggle, mutual/partial match pills, non-repeating **Roll Another** retries, 1-click **Open & Play**, and persistent **Date Night History** where partners can spot **Watched** picks and toggle **Add to Watchlist** / **In Watchlist** directly to save favorites for rewatching. Catalog browsing displays **50 titles per page** with **Previous** (and **`-10`** when `totalPages >= 20`) pinned left, **Next** (and **`+10`**) pinned right, and direct numbered page jumps (`1 … current±N … last`) whose visible window adapts to the container/screen width (`±1` on phones up to `±5` on wide desktop monitors) at both the top and bottom of the list, and persists the chosen sort mode across pages, tabs, and sessions—including **Sort: Random Shuffle**, which generates and saves a complete whole-DB random order per client device (`random_sort_orders`), preserves pagination across pages/reloads, releases immediately when switching to another sort, and regenerates cleanly on re-selection.
* **Remote Panel & Laptop Touchpad Mapping** ([`RemotePanel.tsx`](frontend/src/components/RemotePanel.tsx), [`useTouchpad.ts`](frontend/src/hooks/useTouchpad.ts), [`useKeyboardRemote.ts`](frontend/src/hooks/useKeyboardRemote.ts)): Defaults to a large **Buttons** (D-pad) layout with oversized `64px` directional/OK targets and `44px–48px` transport/volume keys, with instant switching to **Touchpad** (2-finger laptop wheel gestures, optional Pointer-Lock clickpad gliding, mobile single-finger swipe/tap), TV Keyboard Bridge, desktop hotkeys toggle, and video streaming app quick-launch tiles.
* **Independent Multi-Room Control** ([`App.tsx`](frontend/src/App.tsx), [`ws.py`](backend/app/api/ws.py), [`manager.py`](backend/app/atv/manager.py)): Each browser or phone persists its own selected Apple TV locally while reporting active controller counts per room over WebSocket, allowing two household members to control different Apple TVs simultaneously without overwriting each other.
* **Views & Modals**: [`CatalogBrowsePage.tsx`](frontend/src/pages/CatalogBrowsePage.tsx), [`DateNightPanel.tsx`](frontend/src/components/DateNightPanel.tsx), [`MediaDetailModal.tsx`](frontend/src/components/MediaDetailModal.tsx), [`SearchPage.tsx`](frontend/src/pages/SearchPage.tsx), [`LiveStatusPage.tsx`](frontend/src/pages/LiveStatusPage.tsx), [`SetupPage.tsx`](frontend/src/pages/SetupPage.tsx), [`MissingAppModal.tsx`](frontend/src/components/MissingAppModal.tsx), and [`PairingModal.tsx`](frontend/src/components/PairingModal.tsx).

---

## 6. Configuration & Environment Variables

Settings can be configured via `.env` (see [`.env.example`](.env.example)) or updated live via **Setup** (persisted in SQLite):

| Variable | Default | Description |
| :--- | :--- | :--- |
| `HOMEHUB_HOST` | `0.0.0.0` | Interface bind host (guarded by LAN-only middleware) |
| `HOMEHUB_PORT` | `8484` | Web UI and API listening port |
| `HOMEHUB_DATA_DIR` | `~/.local/share/appletv-homehub` | Local storage for SQLite DB, artwork cache, and `pyatv` pairing keys |
| `HOMEHUB_WATCH_REGION` | `US` | Default ISO 3166-1 country code for watch provider lookup |
| `HOMEHUB_TMDB_API_KEY` | `""` | Optional TMDB v3 API key or v4 Read Access Token |
| `HOMEHUB_WATCHMODE_API_KEY` | `""` | Optional Watchmode key for direct stream deep-link URL lookup |
| `HOMEHUB_DTDD_API_KEY` | `""` | Optional DoesTheDogDie key for crowd-sourced advisory reasons (Nudity, Language, etc.) |
| `HOMEHUB_SYNC_ENABLED` | `true` | Enable parallel background catalog syncing once keys are present |
| `HOMEHUB_SYNC_PAGES_PER_BATCH` | `10` | Discover pages fetched per media type per TMDB batch |
| `HOMEHUB_SYNC_MAX_DISCOVER_PAGES` | `500` | Maximum TMDB discover pages per media type (`500` = TMDB ceiling, `10,000` titles) |
| `HOMEHUB_SYNC_ACTIVE_INTERVAL_SEC` | `10` | Seconds between TMDB batches while catching up |
| `HOMEHUB_SYNC_BATCH_INTERVAL_SEC` | `1800` | Idle refresh interval (seconds) after completing a full discover pass |
| `HOMEHUB_TMDB_MAX_RPS` / `HOMEHUB_TMDB_CONCURRENCY` | `35.0` / `12` | TMDB adaptive token-bucket rate & concurrency (`429 Retry-After` AIMD backoff) |
| `HOMEHUB_WATCHMODE_MAX_RPS` / `HOMEHUB_WATCHMODE_CONCURRENCY` | `10.0` / `4` | Watchmode rate/concurrency (`100` titles/batch) |
| `HOMEHUB_WATCHMODE_RESERVE_CREDITS` | `40` | Monthly Watchmode credits reserved for interactive Play clicks before pausing background caching |
| `HOMEHUB_DTDD_MAX_RPS` / `HOMEHUB_DTDD_CONCURRENCY` | `6.0` / `4` | DoesTheDogDie adaptive AIMD rate/concurrency (`100` titles/batch) |
| `HOMEHUB_ITUNES_MAX_RPS` | `0.31` | Apple iTunes Search pacing (`~18.6/min`, matching Apple's `~20/min` limit) |
| `HOMEHUB_ARTWORK_CACHE_MAX_MB` | `750` | Maximum local disk cache size for posters/backdrops/stills |
| `HOMEHUB_MOCK_MODE` | `false` | Use `MockAppleTVAdapter` simulated household instead of real LAN Apple TVs |
| `HOMEHUB_SYNC_PEERS` | `""` | Comma-separated SSH targets (`u@n2.local,u@n3.local`) for `1..N` DB/pairing/artwork replication (self auto-skipped) |
| `HOMEHUB_CLUSTER_PEERS` | `""` | Comma-separated peer HTTP(S) base URLs (auto-derived from `HOMEHUB_SYNC_PEERS` + port if unset) |
| `HOMEHUB_NODE_PRIORITY` | `100` (`10` if default) | Integer election rank per server (lower promotes first; `10`, `20`, `30`, … for N-node clusters) |
| `HOMEHUB_SYNC_PEER` / `HOMEHUB_PEER_URL` | `""` | Single-peer shorthand aliases (merged cleanly with `HOMEHUB_SYNC_PEERS` / `HOMEHUB_CLUSTER_PEERS`) |
| `HOMEHUB_IS_DEFAULT_HOST` | `false` | Legacy shorthand equivalent to `HOMEHUB_NODE_PRIORITY=10` |
| `HOMEHUB_FAILOVER_ENABLED` | `true` | Enable Active/Standby heartbeat monitoring and automatic failover when peers are configured |
| `HOMEHUB_FAILOVER_POLL_INTERVAL_SEC` | `5.0` | Seconds between peer `/api/health` heartbeats |
| `HOMEHUB_FAILOVER_MISS_THRESHOLD` | `3` | Consecutive missed heartbeats before Rank `0` standby promotes (`3 × 5s = 15s`) |
| `HOMEHUB_FAILOVER_NON_DEFAULT_WAIT_SEC` | `15.0` | Startup / router-recovery listening window for secondary priority nodes |
| `HOMEHUB_FAILOVER_RANK_DELAY_SEC` | `4.0` | Extra staggered delay per rank (`rank × delay`) across `3+` node clusters to prevent multi-standby races |
| `HOMEHUB_FAILOVER_COOLDOWN_SEC` | `60.0` | Minimum dwell cooldown between automatic failover transitions |
| `HOMEHUB_LAN_WITNESS_ENABLED` | `true` | Require local router gateway reachability before promoting (blocks false failover on router reboot) |
| `HOMEHUB_MDNS_ALIAS` | `homehub.local` | Floating mDNS hostname advertised via `avahi-publish` by whichever node is active |

---

## 7. Repository Structure

```text
AppleTV-HomeHub/
├── .env.example                            # Example environment configuration
├── .gitignore                              # Git ignore rules for venv, node_modules, dist, SQLite DBs
├── LICENSE                                 # PolyForm Noncommercial License 1.0.0
├── README.md                               # Project documentation and architecture reference
├── pyproject.toml                          # Python 3.12 dependencies and pytest config
├── backend/
│   └── app/
│       ├── main.py                         # FastAPI app, StandbyFailoverMiddleware, static SPA serving
│       ├── cluster.py                      # Two-node Active/Standby HA failover, LAN witness & floating mDNS
│       ├── config.py                       # Pydantic settings, sync.env fallback & cluster config
│       ├── security.py                     # LAN-only IP filter and DNS-rebinding protection
│       ├── state.py                        # Lifecycle dependency container
│       ├── api/
│       │   ├── catalog.py                  # Browse, search, episodes, flags, artwork proxy, sync endpoints
│       │   ├── devices.py                  # Scan, PIN pairing, activate, rename, app rescan endpoints
│       │   ├── providers.py                # Provider matrix, missing-app preflight, stream launcher
│       │   ├── remote.py                   # D-pad, touchpad swipe, volume, keyboard, app launch endpoints
│       │   ├── settings.py                 # Masked settings, region config, health endpoint
│       │   └── ws.py                       # WebSocket live state hub & low-latency swipe handler
│       ├── atv/
│       │   ├── adapter.py                  # Abstract AppleTVAdapter protocol contract
│       │   ├── manager.py                  # Persistent connection pool, auto-reconnect, WS broadcast
│       │   ├── mock_adapter.py             # Simulated multi-Apple-TV household for offline/E2E testing
│       │   ├── models.py                   # Typed device, snapshot, pairing, and remote models
│       │   └── pyatv_adapter.py            # Production pyatv + Avahi mDNS adapter
│       ├── catalog/
│       │   ├── data/
│       │   │   ├── WordNet_license.txt     # Princeton WordNet 2.1 third-party thesaurus license
│       │   │   └── thesaurus_en.tsv.gz     # Compact 114,975-headword offline English thesaurus
│       │   ├── artwork.py                  # Bounded concurrent local disk poster/backdrop cache
│       │   ├── date_night.py               # Two-person interest parser & mutual-overlap random matcher
│       │   ├── dtdd.py                     # Adaptive AIMD DoesTheDogDie advisory enrichment client
│       │   ├── itunes.py                   # Rate-paced (~19/min) Apple/iTunes deep-link lookup
│       │   ├── rate_limiter.py             # Async token-bucket + 429 AIMD limiter & Watchmode quota tracker
│       │   ├── sync_worker.py              # Parallel 4-service max-allowed background sync worker
│       │   ├── thesaurus.py                # Offline English thesaurus & stem lookup helper
│       │   ├── tmdb.py                     # Concurrent async TMDB v3 client (35 req/s + 429 backoff)
│       │   └── youtube.py                  # Zero-key YouTube search scraper
│       ├── db/
│       │   ├── repository.py               # Async SQLite + FTS5 repository
│       │   └── schema.sql                  # Database schema & FTS5 virtual table
│       └── providers/
│           ├── deeplinks.py                # 3-tier deep-link resolver & missing-app preflight guard
│           └── registry.py                 # Declarative 11-provider metadata registry
├── deploy/
│   ├── appletv-homehub.service             # Linux user systemd unit template
│   ├── appletv-homehub-dbsync.service      # N-node SQLite/pairing/artwork sync oneshot unit
│   ├── appletv-homehub-dbsync.timer        # 5-minute systemd user timer for automatic DB sync
│   ├── service_common.sh                   # Shared port parsing, DB sync timer & process helpers
│   └── sync_db.py                          # Atomic SQLite backup + SSH/rsync N-node DB sync & guard
├── examples/
│   ├── README.md                           # Single-node and 1..N multi-server setup guide
│   ├── single-node.env.example             # Minimal single-host environment template
│   └── multi-node-cluster.env.example      # Multi-node (2..N) HA priority & sync template
├── sync-db.sh                              # Manual/CLI helper for DB sync status, push, pull & timer
├── start.sh                                # Preflight DB sync / --takeover & start service cleanly
├── restart.sh                              # Stop and cleanly restart appletv-homehub.service
├── stop.sh                                 # Stop appletv-homehub.service & push DB snapshot to peer
├── frontend/
│   ├── index.html                          # SPA HTML shell
│   ├── package.json                        # React 19, Vite, Tailwind v4, Lucide icons
│   ├── tsconfig.json                       # Strict TypeScript config
│   ├── vite.config.ts                      # Vite dev proxy & production dist build config
│   └── src/
│       ├── App.tsx                         # Root layout (TopBar, Workspace, Pinned Remote, Mobile Nav)
│       ├── index.css                       # Living-room dark theme & touchpad surface styles
│       ├── types.ts                        # Shared TypeScript API/WebSocket interfaces
│       ├── api/client.ts                   # Typed REST client & MissingAppException
│       ├── hooks/
│       │   ├── useKeyboardRemote.ts        # Optional desktop hotkey bridge
│       │   ├── useTouchpad.ts              # 2-finger trackpad wheel, Pointer-Lock clickpad & touch swipe
│       │   └── useWebSocket.ts             # Auto-reconnecting WebSocket state client
│       ├── components/
│       │   ├── DateNightPanel.tsx          # Dual-interest random Date Night recommender & Roll Another card
│       │   ├── MediaCard.tsx               # Catalog poster card with provider & ownership badges
│       │   ├── MediaDetailModal.tsx        # Title details, Owned toggle, Season/Episode picker & launch
│       │   ├── MissingAppModal.tsx         # Per-device missing-app reminder & App Store shortcut
│       │   ├── PairingModal.tsx            # 4-digit Apple TV PIN pairing dialog
│       │   ├── RemotePanel.tsx             # Touchpad/D-pad, Volume, Power, Keyboard & App Grid
│       │   ├── TopBar.tsx                  # Active Apple TV switcher & navigation tabs
│       │   └── ui/
│       │       ├── Modal.tsx               # Accessible dark-glass modal dialog
│       │       ├── SelectDropdown.tsx      # 100% custom themed accessible dropdown popover
│       │       └── Toast.tsx               # Actionable toast notifications
│       └── pages/
│           ├── CatalogBrowsePage.tsx       # Local Browse Movies & Browse TV Shows views
│           ├── LiveStatusPage.tsx          # Whole-house real-time Apple TV status cards
│           ├── SearchPage.tsx              # Unified Movies/TV + zero-key YouTube search
│           └── SetupPage.tsx               # Discovery/pairing wizard, provider matrix, sync & diagnostics
└── tests/
    └── e2e/
        ├── mock_upstreams.py               # Local HTTP mock servers for TMDB, YouTube, iTunes & Watchmode
        └── test_homehub_e2e.py             # Playwright Chromium + FastAPI end-to-end test suite
```

---

## 8. Testing

End-to-end tests drive the real compiled SPA in headless Chromium against a live FastAPI + Uvicorn server, `MockAppleTVAdapter`, and local mock HTTP upstream metadata servers:

```bash
# Build frontend bundle and run the Playwright + FastAPI E2E suite
cd frontend && npm run build && cd ..
.venv/bin/pytest -v tests/e2e/test_homehub_e2e.py
```

Covered scenarios:
* LAN-only IP enforcement, DNS-rebinding `Host` blocking, cross-origin `POST` protection, `/api/lan-qr` active-URL allowlist validation, and masked API key handling
* LAN discovery, wrong/valid 4-digit PIN pairing, automatic installed-app union, per-device missing-app detection, and scannable `qrencode` phone onboarding QR code in Setup
* Zero-key YouTube search and direct `youtube://` playback over WebSocket
* Pinned right-hand remote defaulting to oversized **Buttons** controls, Touchpad 2-finger wheel swipes, volume controls, and TV keyboard bridge (remaining visible and clickable on the right edge even while a video detail card or missing-app modal is open)
* Simultaneous multi-client multi-room control (desktop on Living Room 4K + mobile browser context on Bedroom HD with independent active-device state and live WebSocket controller counts) and mobile (`390x844`) responsive bottom-tab Remote layout
* TMDB/Watchmode/DoesTheDogDie setup (masked keys + `Enrich Advisories`), local catalog batch sync, local disk artwork caching, automatic on-search full hydration for missing Browse & Search titles (pulling TMDB metadata/providers/artwork, Watchmode & Apple TV links, TV Season 1 episodes, and DTDD advisories into SQLite without opening detail modals), Browse Movies/TV database-driven dropdown facets with live counts (`Nudity` shown strictly when present in discovered titles and expanded dynamically after DTDD enrichment), content rating filters (`R` / `Above R`), 50-per-page top/bottom responsive pagination (`Previous`/`-10` left, adaptive width-aware `1 … current±N … last`, `+10`/`Next` right), **Date Night** dual-interest random matching (Movie vs TV view scoping, cloned offline English thesaurus expansion such as `cyberpunk` → `hacker` and `abnormal` → `anomalous`, `Unwatched Only` filtering against `play_history`, mutual-overlap priority, `Roll Another` session non-repeat, persistent `date_night_history` with `Watched` indicators, direct **Add to Watchlist** integration into the Browse Watchlist filter, `localStorage` persistence, and `Open & Play`), persistent sort mode across reloads/contexts/tabs (including per-device whole-DB **Sort: Random Shuffle** preservation across pages/reloads, immediate SQLite release when switched away, independent orders per device, and full regeneration on re-selection), Owned on Apple TV toggles, direct Tubi/Netflix launches, and `web_url` keyboard-bridge fallback
* Missing-app preflight modal (`409`) -> App Store launch -> re-scan recovery -> Apple TV Hub routing (`Via Apple TV` for Peacock/Paramount+/Starz/Hulu with bare root `tv.apple.com/` filtering), Live Status reconnect recovery, and mobile (`390x844`) responsive bottom-tab Remote layout
* N-node Active/Standby HA failover (`test_active_standby_ha_failover_and_browser_recovery` + `test_multi_node_n_instance_cluster_failover_and_targeted_handoff`): 2-node and 3-node (`1..N`) cluster election sharing a single `cluster_peers` list (auto-skipping self), standby `302`/`307` redirects, open-redirect sanitization, LAN-only `/api/health` CORS, router-outage LAN Witness guard with `503` fallback, staggered priority-rank failover without split-brain, targeted **Hand Off Here** browser migration onto any chosen node, and multi-peer `HOMEHUB_SYNC_PEERS` CLI resolution without shell/self leakage
* Max-throughput adaptive rate limiting (`test_max_throughput_adaptive_rate_limiters_and_quota_reserve`): Watchmode live `X-Account-Quota` / `X-RateLimit-Remaining` header tracking halting background caching cleanly at the interactive credit reserve, DTDD HTTP `429 Retry-After` AIMD rate halving, and Apple iTunes pre-caching for Apple TV Hub titles

---

## 9. Ethics, Provenance & Licensing

### ⚖️ Provenance & Privacy
* **100% Local Network Control**: All Apple TV discovery, pairing tokens, control messages, and playback history stay strictly on your local network and CachyOS filesystem—no cloud accounts, telemetry, or analytics.
* **Built With**: Python (`FastAPI`, `pyatv`, `aiosqlite`), React, TypeScript, Tailwind CSS, and Lucide icons.

### ⚖️ Software License & Commercial Inquiries
* **Non-Commercial Use (Free, Source-Available)**: **AppleTV-HomeHub** is licensed for personal, hobbyist, educational, and non-commercial use under the **[PolyForm Noncommercial License 1.0.0](LICENSE)**.
* **Commercial Licensing Inquiries**: Commercial use (inside a company, in a paid product or service, or for profit) requires a separate license from [Todd0042](https://github.com/Todd0042).
* **Third-Party Lexical Data**: The bundled English thesaurus index ([`thesaurus_en.tsv.gz`](backend/app/catalog/data/thesaurus_en.tsv.gz)) is compiled from LibreOffice's `th_en_US_v2` thesaurus derived from **Princeton WordNet 2.1** and retains Princeton University's original permissive copyright notice in [`WordNet_license.txt`](backend/app/catalog/data/WordNet_license.txt).

---

<p align="center">
  If you enjoy AppleTV-HomeHub, consider supporting its development:<br/><br/>
  <a href="https://ko-fi.com/todd0042" target="_blank">
    <img src="https://img.shields.io/badge/☕_Support_AppleTV--HomeHub_on_Ko--fi-F16061?style=for-the-badge&logo=ko-fi&logoColor=white" alt="Support on Ko-fi">
  </a>
</p>

---

<p align="center">
  <a href="https://ko-fi.com/todd0042">
    <img src="https://raw.githubusercontent.com/Todd0042/creator-assets/main/banners/todd_creator_banner_v2.0.png" alt="Support Todd on Ko-fi" width="100%" />
  </a>
</p>
