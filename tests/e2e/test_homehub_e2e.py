"""Realistic end-to-end Playwright + FastAPI test suite for AppleTV-HomeHub."""

from __future__ import annotations

import json
import shutil
import socket
import sqlite3
import threading
import time
from pathlib import Path
from typing import Iterator

import httpx
import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from backend.app.atv.models import InstalledApp
from backend.app.atv.mock_adapter import MockAppleTVAdapter
from backend.app.config import Settings
from backend.app.main import create_app
from tests.e2e.mock_upstreams import create_mock_upstream_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _ThreadedUvicorn:
    """Runs an ASGI app inside a background daemon thread for live browser & HTTP E2E tests."""

    def __init__(self, app, host: str, port: int) -> None:
        self.config = uvicorn.Config(app, host=host, port=port, log_level="warning")
        self.server = uvicorn.Server(self.config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self) -> None:
        self.thread.start()
        deadline = time.time() + 10.0
        while not self.server.started and time.time() < deadline:
            time.sleep(0.05)
        if not self.server.started:
            raise RuntimeError("Threaded uvicorn server failed to start")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5.0)


@pytest.fixture(scope="module")
def e2e_env(tmp_path_factory) -> Iterator[dict]:
    """Spin up local Mock Upstream server + real AppleTV-HomeHub server with MockAppleTVAdapter."""
    data_dir = tmp_path_factory.mktemp("homehub_e2e_data")
    # Pre-seed a legacy SQLite DB missing content_rating/rating_reasons_json to verify startup migration
    legacy_conn = sqlite3.connect(str(data_dir / "homehub.db"))
    legacy_conn.executescript(
        """
        CREATE TABLE media_items (
            id TEXT PRIMARY KEY,
            tmdb_id INTEGER NOT NULL,
            media_type TEXT NOT NULL,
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
            owned_apple_library INTEGER NOT NULL DEFAULT 0,
            in_watchlist INTEGER NOT NULL DEFAULT 0,
            last_synced_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    legacy_conn.close()
    upstream_port = _find_free_port()
    hub_port = _find_free_port()

    upstream_app = create_mock_upstream_app()
    upstream_srv = _ThreadedUvicorn(upstream_app, "127.0.0.1", upstream_port)
    upstream_srv.start()

    mock_adapter = MockAppleTVAdapter(start_paired=False)
    settings = Settings(
        host="127.0.0.1",
        port=hub_port,
        data_dir=data_dir,
        mock_mode=True,
        sync_enabled=False,
        sync_request_interval_sec=0.02,
        tmdb_base_url=f"http://127.0.0.1:{upstream_port}/tmdb",
        tmdb_image_base_url=f"http://127.0.0.1:{upstream_port}/images",
        youtube_base_url=f"http://127.0.0.1:{upstream_port}/youtube",
        itunes_base_url=f"http://127.0.0.1:{upstream_port}/itunes",
        watchmode_base_url=f"http://127.0.0.1:{upstream_port}/watchmode",
        dtdd_base_url=f"http://127.0.0.1:{upstream_port}/dtdd",
    )
    hub_app = create_app(settings=settings, adapter=mock_adapter)
    hub_srv = _ThreadedUvicorn(hub_app, "127.0.0.1", hub_port)
    hub_srv.start()

    yield {
        "base_url": f"http://127.0.0.1:{hub_port}",
        "ws_url": f"ws://127.0.0.1:{hub_port}/ws",
        "port": hub_port,
        "data_dir": data_dir,
        "adapter": mock_adapter,
        "hub_app": hub_app,
    }

    hub_srv.stop()
    upstream_srv.stop()


def test_lan_security_and_dns_rebinding_guardrails(e2e_env: dict) -> None:
    """Verify untrusted Host headers and cross-site Origins are blocked while LAN clients work."""
    base = e2e_env["base_url"]
    with httpx.Client() as client:
        ok = client.get(f"{base}/api/health")
        assert ok.status_code == 200
        assert ok.json()["app"] == "AppleTV-HomeHub"

        bad_host = client.get(f"{base}/api/health", headers={"Host": "evil.attacker.com:8484"})
        assert bad_host.status_code == 403
        assert "DNS-rebinding" in bad_host.json()["detail"]

        bad_origin = client.post(
            f"{base}/api/devices/scan",
            headers={"Origin": "https://evil.attacker.com"},
            json={},
        )
        assert bad_origin.status_code == 403

        bad_qr = client.get(f"{base}/api/lan-qr", params={"url": "https://evil.attacker.com/"})
        assert bad_qr.status_code == 400
        if shutil.which("qrencode"):
            ok_qr = client.get(f"{base}/api/lan-qr")
            assert ok_qr.status_code == 200
            assert "image/svg+xml" in ok_qr.headers["content-type"]
            assert "<svg" in ok_qr.text

        # Unregistered /api/* POST routes must return 404 JSON rather than 405 Method Not Allowed from SPA catch-all
        missing_api = client.post(f"{base}/api/nonexistent-endpoint", json={})
        assert missing_api.status_code == 404
        assert "not found" in missing_api.json()["detail"].lower()


def test_full_household_e2e_workflow_desktop_and_mobile(e2e_env: dict) -> None:
    """Run complete realistic household journey in Chromium across desktop and mobile viewports."""
    base_url: str = e2e_env["base_url"]
    adapter: MockAppleTVAdapter = e2e_env["adapter"]
    data_dir: Path = e2e_env["data_dir"]

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()

        # 1. Initial load without any TMDB key or paired Apple TVs
        page.goto(base_url, wait_until="networkidle")
        assert page.locator("select").count() == 0, "Zero native OS <select> elements should exist"

        # Desktop Remote sidebar is always pinned on right-hand side
        pinned_remote = page.get_by_label("Pinned Apple TV Remote")
        assert pinned_remote.is_visible()

        main = page.locator("main")

        # 2. Setup Wizard: Scan LAN -> Pair Living Room 4K & Bedroom HD
        page.get_by_role("button", name="Setup", exact=True).click()
        main.get_by_role("button", name="Scan Network").click()
        main.get_by_text("Living Room Apple TV 4K").first.wait_for()
        main.get_by_text("Bedroom Apple TV HD").first.wait_for()
        main.get_by_text("Den Apple TV (3rd Gen)").first.wait_for()

        # Test wrong PIN rejection first on Living Room Apple TV 4K
        main.get_by_role("button", name="Pair Living Room Apple TV 4K").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_placeholder("e.g. 1234").fill("0000")
        dialog.get_by_role("button", name="Complete Pairing").click()
        dialog.get_by_text("Invalid PIN code").wait_for()

        # Now pair with valid PIN 1234
        dialog.get_by_placeholder("e.g. 1234").fill("1234")
        dialog.get_by_role("button", name="Complete Pairing").click()
        page.get_by_text("Paired Living Room Apple TV 4K").wait_for()

        # Pair Bedroom Apple TV HD as well (missing Peacock & Starz)
        main.get_by_role("button", name="Pair Bedroom Apple TV HD").click()
        dialog.get_by_placeholder("e.g. 1234").fill("1234")
        dialog.get_by_role("button", name="Complete Pairing").click()
        page.get_by_text("Paired Bedroom Apple TV HD").wait_for()

        # Verify provider matrix detects missing Peacock on Bedroom Apple TV HD
        main.get_by_text("Missing on: Bedroom Apple TV HD").first.wait_for()

        # Verify phone-connect LAN QR code renders via qrencode and switches URL cleanly
        if shutil.which("qrencode"):
            qr_img = main.get_by_role("img", name="QR code to open AppleTV-HomeHub on phone")
            qr_img.wait_for()
            page.wait_for_function(
                "() => { const el = document.querySelector('img[alt=\"QR code to open AppleTV-HomeHub on phone\"]'); return Boolean(el && el.complete && el.naturalWidth > 0); }"
            )
            mdns_btn = main.locator("button:has-text('.local:')").first
            mdns_btn.click()
            assert ".local" in (qr_img.get_attribute("src") or "")
            page.wait_for_function(
                "() => { const el = document.querySelector('img[alt=\"QR code to open AppleTV-HomeHub on phone\"]'); return Boolean(el && el.complete && el.naturalWidth > 0); }"
            )

        # 3. Zero-Key YouTube Search & Playback + Pinned Remote Controls
        page.get_by_role("button", name="Search & YouTube").click()
        main.get_by_placeholder("Search any movie, TV series, or YouTube video…").fill("CachyOS")
        main.get_by_role("button", name="Search Everything").click()
        main.get_by_text("CachyOS — Deep Dive Tour").wait_for()
        main.get_by_role("button", name="Play on Living Room Apple TV 4K").click()
        page.get_by_text("Playing on Living Room Apple TV 4K").wait_for()

        assert any(
            entry.get("target") == "youtube://watch?v=CachyOS123"
            for entry in adapter.devices["atv-living-4k"].command_log
        )

        # Remote defaults to larger Buttons pad; verify big buttons work, then switch to Touchpad for 2-finger swipe
        button_pad = pinned_remote.get_by_test_id("remote-button-pad")
        button_pad.wait_for()
        assert pinned_remote.get_by_test_id("remote-touchpad-surface").count() == 0
        up_btn = button_pad.get_by_role("button", name="Up")
        up_box = up_btn.bounding_box()
        assert up_box is not None and up_box["height"] >= 60 and up_box["width"] >= 70
        with page.expect_response(lambda r: "/api/remote/atv-living-4k/button" in r.url and r.status == 200):
            up_btn.click()

        pinned_remote.get_by_role("button", name="Touchpad").click()
        touchpad = pinned_remote.get_by_test_id("remote-touchpad-surface")
        box = touchpad.bounding_box()
        assert box is not None
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.wheel(120, 0)
        page.wait_for_timeout(200)
        assert any(c.get("type") == "swipe" for c in adapter.devices["atv-living-4k"].command_log)
        pinned_remote.get_by_role("button", name="Buttons").click()

        pinned_remote.get_by_role("button", name="Volume Up").click()
        pinned_remote.get_by_placeholder("Type text to Apple TV…").fill("homehub search")
        pinned_remote.get_by_role("button", name="Send text to Apple TV").click()
        page.wait_for_timeout(150)
        assert adapter.devices["atv-living-4k"].keyboard_text == "homehub search"
        assert adapter.devices["atv-living-4k"].volume == 50.0

        # Remote launcher shows only video streaming apps (11 providers, excludes non-video Spotify)
        pinned_remote.get_by_text("Streaming Apps (11)").wait_for()
        assert pinned_remote.get_by_role("button", name="Spotify").count() == 0

        # 4. Configure TMDB & Watchmode keys, trigger catalog sync, verify local disk artwork cache
        page.get_by_role("button", name="Setup", exact=True).click()
        main.get_by_placeholder("Paste TMDB API key or Read Token").fill("test-tmdb-key-123456")
        main.get_by_placeholder("Optional Watchmode key").fill("test-wm-key-987654")
        main.get_by_role("button", name="Save API & Region Settings").click()
        page.get_by_text("Settings saved").wait_for()

        # Verify keys are masked in GET /api/settings
        with httpx.Client() as client:
            s_resp = client.get(f"{base_url}/api/settings").json()
            assert s_resp["has_tmdb_key"] is True
            assert "123456" not in s_resp["tmdb_key_masked"]

        main.get_by_role("button", name="Sync Batch Now").click()
        page.get_by_text("Catalog batch synced").wait_for()

        # Artwork files must be cached locally on disk
        cached_jpgs = list((data_dir / "artwork_cache").rglob("*.jpg"))
        assert len(cached_jpgs) >= 2, "Poster artwork should be cached on local disk"

        # 5. Browse Movies + Custom Themed Dropdowns + Owned on Apple TV toggle
        page.get_by_role("button", name="Browse Movies").click()
        main.get_by_text("The Matrix").wait_for()
        main.get_by_text("Neon Horizon").wait_for()

        # Filter using Custom Themed Provider Dropdown -> Tubi (Neon Horizon has Netflix + Tubi; Tubi should become default/first!)
        main.get_by_label("Filter by provider").click()
        page.get_by_role("option", name="Tubi").click()
        main.get_by_text("Neon Horizon").wait_for()
        page.wait_for_timeout(150)
        assert main.get_by_text("The Matrix").count() == 0

        # Verify filtered provider (Tubi) is placed first & highlighted, and Watchmode caches ALL provider links on open!
        main.get_by_text("Neon Horizon").click()
        play_buttons = dialog.locator("button:has-text('Play via')")
        play_buttons.first.wait_for()
        assert "Play via Tubi" in play_buttons.first.inner_text()
        play_buttons.first.get_by_text("Direct").wait_for()
        play_buttons.first.click()
        page.get_by_text("Tubi launched cleanly.").wait_for()
        assert any(
            entry.get("target") == "https://tubitv.com/movies/991396"
            for entry in adapter.devices["atv-living-4k"].command_log
        )
        dialog.get_by_role("button", name="Close modal").click()

        # Reset provider filter back to All Providers
        main.get_by_label("Filter by provider").click()
        page.get_by_role("option", name="All Providers").click()
        main.get_by_text("The Matrix").wait_for()

        # Filter by Content Rating (Up to PG-13 -> Neon Horizon only; Rated R -> The Matrix only; Above R -> Midnight Cut only)
        main.get_by_label("Filter by content rating").click()
        page.get_by_role("option", name="Up to PG-13").click()
        main.get_by_text("Neon Horizon").wait_for()
        page.wait_for_timeout(150)
        assert main.get_by_text("The Matrix").count() == 0
        assert main.get_by_text("Midnight Cut").count() == 0

        main.get_by_label("Filter by content rating").click()
        page.get_by_role("option", name="Rated R", exact=True).click()
        main.get_by_text("The Matrix").wait_for()
        page.wait_for_timeout(150)
        assert main.get_by_text("Midnight Cut").count() == 0
        assert main.get_by_text("Neon Horizon").count() == 0

        main.get_by_label("Filter by content rating").click()
        page.get_by_role("option", name="Above R").click()
        main.get_by_text("Midnight Cut").wait_for()
        page.wait_for_timeout(150)
        assert main.get_by_text("The Matrix").count() == 0
        assert main.get_by_text("Neon Horizon").count() == 0

        main.get_by_label("Filter by content rating").click()
        page.get_by_role("option", name="PG & Above").click()
        main.get_by_text("The Matrix").wait_for()
        main.get_by_text("Neon Horizon").wait_for()
        main.get_by_text("Midnight Cut").wait_for()

        main.get_by_label("Filter by content rating").click()
        page.get_by_role("option", name="All Content Ratings").click()

        # Filter by Rating Reasons (Hide: Violence -> Neon Horizon only; Has: Violence -> The Matrix only)
        main.get_by_label("Filter by rating reasons").click()
        page.get_by_role("option", name="Hide: Violence").click()
        main.get_by_text("Neon Horizon").wait_for()
        page.wait_for_timeout(150)
        assert main.get_by_text("The Matrix").count() == 0

        main.get_by_label("Filter by rating reasons").click()
        page.get_by_role("option", name="Has: Violence").click()
        main.get_by_text("The Matrix").wait_for()
        page.wait_for_timeout(150)
        assert main.get_by_text("Neon Horizon").count() == 0

        main.get_by_label("Filter by rating reasons").click()
        assert page.get_by_role("option", name="Has: Gambling").count() == 0
        page.get_by_role("option", name="Has: Nudity").click()
        main.get_by_text("Midnight Cut").wait_for()
        page.wait_for_timeout(150)
        assert main.get_by_text("The Matrix").count() == 0

        main.get_by_label("Filter by rating reasons").click()
        page.get_by_role("option", name="All Rating Reasons").click()
        main.get_by_text("Neon Horizon").wait_for()

        # Open The Matrix, mark Owned on Apple TV, close, verify Owned filter works
        main.get_by_text("The Matrix").click()
        dialog.get_by_text("Rated R").wait_for()
        dialog.get_by_text("Violence").wait_for()
        dialog.get_by_role("button", name="Mark Owned on Apple TV").click()
        dialog.get_by_role("button", name="Owned on Apple TV", exact=True).wait_for()
        dialog.get_by_role("button", name="Close modal").click()

        main.get_by_role("button", name="Owned on Apple TV").click()
        main.get_by_text("The Matrix").wait_for()
        page.wait_for_timeout(200)
        assert main.get_by_text("Neon Horizon").count() == 0

        # 6. Browse TV Shows + TV Content Rating Dropdown + Season Dropdown + Episode Watchmode Deep-Link Launch
        page.get_by_role("button", name="Browse TV Shows").click()
        main.get_by_text("Signal Valley").wait_for()
        main.get_by_text("Galaxy Harbor").wait_for()

        # Filter TV Shows by Rated TV-14 -> Signal Valley only, then reset
        main.get_by_label("Filter by content rating").click()
        page.get_by_role("option", name="Rated TV-14").click()
        main.get_by_text("Signal Valley").wait_for()
        page.wait_for_timeout(150)
        assert main.get_by_text("Galaxy Harbor").count() == 0

        main.get_by_label("Filter by content rating").click()
        page.get_by_role("option", name="All Content Ratings").click()
        main.get_by_text("Galaxy Harbor").wait_for()

        # DB-driven facets on TV Shows omit reasons with 0 matching shows (e.g. Nudity)
        main.get_by_label("Filter by rating reasons").click()
        assert page.get_by_role("option", name="Has: Nudity").count() == 0
        assert page.get_by_role("option", name="Has: Violence").count() == 1
        page.get_by_role("option", name="All Rating Reasons").click()

        main.get_by_text("Signal Valley").click()
        dialog.get_by_text("Rated TV-14").wait_for()

        # Change season using custom themed Season dropdown -> Season 2
        dialog.get_by_label("Select season").click()
        dialog.get_by_role("option", name="Season 2").click()
        dialog.get_by_text("The Resonance (S2)").wait_for()

        # Play Episode 2 via Netflix -> Watchmode resolves nflx://www.netflix.com/watch/991396
        dialog.get_by_role("button", name="Play Episode 2").click()
        page.get_by_text("Playing on Living Room Apple TV 4K").wait_for()
        assert any(
            entry.get("target") == "nflx://www.netflix.com/watch/991396"
            for entry in adapter.devices["atv-living-4k"].command_log
        )
        dialog.get_by_role("button", name="Close modal").click()

        # 7. Per-Device Missing-App Guardrail -> App Store -> Install -> Re-scan & Retry!
        # Switch active Apple TV to Bedroom Apple TV HD via Top Bar Custom Dropdown
        page.get_by_label("Active Apple TV selector").click()
        page.get_by_role("option", name="Bedroom Apple TV HD").click()

        # Open Peacock-exclusive show "Galaxy Harbor" and verify Apple TV Hub badge + missing-app guardrail
        main.get_by_text("Galaxy Harbor").click()
        dialog = page.get_by_role("dialog")
        peacock_btn = dialog.get_by_role("button", name="Play via Peacock")
        peacock_btn.wait_for()
        assert "Via Apple TV" in peacock_btn.inner_text()
        peacock_btn.click()

        # MissingAppModal must intercept and remind user to install & sign in
        page.get_by_text("Peacock Isn't Installed on Bedroom Apple TV HD").wait_for()
        page.get_by_role("button", name="Open App Store on Bedroom Apple TV HD").click()
        page.get_by_text("Opened App Store on Bedroom Apple TV HD").wait_for()
        assert any(
            "itms-apps://" in str(c.get("target", ""))
            for c in adapter.devices["atv-bedroom-hd"].command_log
        )

        # Simulate user installing Peacock on Bedroom Apple TV HD, then clicking Re-scan & Retry
        adapter.devices["atv-bedroom-hd"].apps.append(
            InstalledApp("com.peacocktv.peacock", "Peacock")
        )
        page.get_by_role("button", name="Re-scan & Retry").click()
        page.get_by_text("Playing on Bedroom Apple TV HD").wait_for()
        page.get_by_text("Opened Apple TV hub for Peacock.").wait_for()
        assert any(
            entry.get("target") == "https://tv.apple.com/us/show/galaxy-harbor/umc.cmc.galaxy992001"
            for entry in adapter.devices["atv-bedroom-hd"].command_log
        )
        page.get_by_role("button", name="Close modal").first.click()

        # Open Netflix-only "Midnight Cut" (web_url only on Watchmode free tier) -> clean app launch + TV keyboard prompt
        page.get_by_role("button", name="Browse Movies").click()
        main.get_by_text("Midnight Cut").click()
        dialog = page.get_by_role("dialog")

        # Pinned right-hand Remote sidebar remains unobstructed and clickable even while the video card is open
        remote_aside = page.get_by_label("Pinned Apple TV Remote")
        assert remote_aside.is_visible()
        dialog_box = dialog.bounding_box()
        remote_box = remote_aside.bounding_box()
        assert dialog_box is not None and remote_box is not None
        assert dialog_box["x"] + dialog_box["width"] <= remote_box["x"] + 1
        with page.expect_response(lambda r: "/api/remote/" in r.url and r.url.endswith("/button") and r.status == 200):
            remote_aside.get_by_role("button", name="Volume Up").click()
        assert any(
            c.get("type") == "button" and c.get("button") == "volume_up"
            for c in adapter.devices["atv-bedroom-hd"].command_log
        )
        assert dialog.is_visible()

        netflix_btn = dialog.get_by_role("button", name="Play via Netflix")
        netflix_btn.wait_for()
        assert "Direct" not in netflix_btn.inner_text()
        assert "Via Apple TV" not in netflix_btn.inner_text()
        netflix_btn.click()
        page.get_by_text("Opened Netflix on Bedroom Apple TV HD").wait_for()
        page.get_by_role("button", name='Type "Midnight Cut" on TV').wait_for()
        assert any(
            entry.get("target") == "com.netflix.Netflix"
            for entry in adapter.devices["atv-bedroom-hd"].command_log
        )
        page.get_by_role("button", name="Close modal").first.click()

        # 7B. 50-Per-Page Pagination (Top & Bottom Controls) + Persistent Sort Dropdown
        seed_conn = sqlite3.connect(data_dir / "homehub.db")
        for idx in range(1, 56):
            mid = f"tmdb:movie:{10000 + idx}"
            title = f"Alpha Reel {idx:03d}"
            seed_conn.execute(
                """
                INSERT INTO media_items(
                    id, tmdb_id, media_type, title, original_title, overview,
                    release_year, genres_json, rating, vote_count, popularity,
                    content_rating, rating_reasons_json, last_synced_at, created_at
                ) VALUES (?, ?, 'movie', ?, ?, ?, ?, '["Drama"]', ?, 250, ?, 'PG-13', '[]', datetime('now'), datetime('now'))
                """,
                (
                    mid,
                    10000 + idx,
                    title,
                    title,
                    f"Test catalog movie {idx}",
                    2020 + (idx % 5),
                    6.0 + (idx % 3),
                    20.0 + idx,
                ),
            )
            seed_conn.execute(
                """
                INSERT INTO media_availability(media_id, provider_id, region, offer_type, tmdb_link, updated_at)
                VALUES (?, 'netflix', 'US', 'flatrate', NULL, datetime('now'))
                """,
                (mid,),
            )
        seed_conn.commit()
        seed_conn.close()

        main.get_by_role("button", name="Refresh").click()
        top_pager = main.get_by_test_id("catalog-pagination-top")
        bottom_pager = main.get_by_test_id("catalog-pagination-bottom")
        top_pager.get_by_text("Showing 1–50 of 58 · Page 1 of 2").wait_for()
        bottom_pager.get_by_text("Showing 1–50 of 58 · Page 1 of 2").wait_for()
        assert main.get_by_test_id("catalog-results-grid").locator("> *").count() == 50

        main.get_by_label("Sort catalog").click()
        page.get_by_role("option", name="Sort: Alphabetical (A–Z)").click()
        first_card = main.get_by_test_id("catalog-results-grid").locator("> *").first
        first_card.get_by_text("Alpha Reel 001").first.wait_for()
        top_pager.get_by_role("button", name="Next page").click()
        top_pager.get_by_text("Showing 51–58 of 58 · Page 2 of 2").wait_for()
        expect(main.get_by_test_id("catalog-results-grid").locator("> *")).to_have_count(8)
        assert "Sort: Alphabetical (A–Z)" in main.get_by_label("Sort catalog").inner_text()

        # Reload session & switch tabs -> selected sort persists across reloads and tabs
        page.reload(wait_until="networkidle")
        main.get_by_test_id("catalog-results-grid").locator("> *").first.get_by_text("Alpha Reel 001").first.wait_for()
        assert "Sort: Alphabetical (A–Z)" in main.get_by_label("Sort catalog").inner_text()
        top_pager.get_by_role("button", name="Next page").click()
        bottom_pager.get_by_text("Showing 51–58 of 58 · Page 2 of 2").wait_for()
        expect(main.get_by_test_id("catalog-results-grid").locator("> *")).to_have_count(8)
        bottom_pager.get_by_role("button", name="Previous page").click()
        top_pager.get_by_text("Showing 1–50 of 58 · Page 1 of 2").wait_for()
        expect(main.get_by_test_id("catalog-results-grid").locator("> *")).to_have_count(50)

        page.get_by_role("button", name="Browse TV Shows").click()
        assert "Sort: Alphabetical (A–Z)" in main.get_by_label("Sort catalog").inner_text()

        # 7C. Optional DoesTheDogDie Advisory Enrichment + Masked Key + DB Nudity Facet Growth
        page.get_by_role("button", name="Setup", exact=True).click()
        get_key_link = main.get_by_role("link", name="Get Key")
        assert get_key_link.get_attribute("href") == "https://www.doesthedogdie.com/profile"
        main.get_by_placeholder("Optional DoesTheDogDie API key").fill("test-dtdd-key-654321")
        main.get_by_role("button", name="Save API & Region Settings").click()
        page.get_by_text("Settings saved").wait_for()

        with httpx.Client() as client:
            dtdd_settings = client.get(f"{base_url}/api/settings").json()
            assert dtdd_settings["has_dtdd_key"] is True
            assert "654321" not in dtdd_settings["dtdd_key_masked"]

        main.get_by_role("button", name="Enrich Advisories (100)").click()
        page.get_by_text("Enriched 60 titles with advisories").wait_for()

        page.get_by_role("button", name="Browse Movies").click()
        main.get_by_label("Filter by rating reasons").click()
        page.get_by_role("option", name="Has: Nudity").click()
        main.get_by_text("The Matrix").wait_for()
        main.get_by_text("The Matrix").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_text("Nudity").wait_for()
        dialog.get_by_text("Language").wait_for()
        dialog.get_by_role("button", name="Close modal").click()
        main.get_by_role("button", name="Clear Filters").click()

        # 7D. On-Search Full Hydration for Missing Movies & TV Shows (Browse + Search & YouTube)
        pre_conn = sqlite3.connect(data_dir / "homehub.db")
        assert pre_conn.execute(
            "SELECT COUNT(*) FROM media_items WHERE id IN ('tmdb:movie:777', 'tmdb:tv:888')"
        ).fetchone()[0] == 0
        pre_conn.close()

        browse_search = main.get_by_placeholder("Search or filter movies (auto-fetches if missing)…")
        browse_search.fill("Arrival Protocol")
        main.get_by_text("Arrival Protocol").wait_for()

        # Verify SQLite immediately contains full TMDB, artwork, Watchmode/Apple TV Hub, and DTDD data before opening modal
        post_movie_conn = sqlite3.connect(data_dir / "homehub.db")
        movie_row = post_movie_conn.execute(
            """
            SELECT runtime_minutes, content_rating, imdb_id, rating_reasons_json, watchmode_checked_at, dtdd_checked_at
            FROM media_items WHERE id = 'tmdb:movie:777'
            """
        ).fetchone()
        assert movie_row is not None
        assert movie_row[0] == 114
        assert movie_row[1] == "PG-13"
        assert movie_row[2] == "tt0000777"
        movie_reasons = json.loads(movie_row[3] or "[]")
        assert "Violence" in movie_reasons
        assert "Nudity" in movie_reasons
        assert bool(movie_row[4]) and bool(movie_row[5])
        movie_providers = {
            r[0]
            for r in post_movie_conn.execute(
                "SELECT provider_id FROM media_availability WHERE media_id = 'tmdb:movie:777'"
            ).fetchall()
        }
        assert {"peacock", "apple_tv"}.issubset(movie_providers)
        movie_links = {
            r[0]: r[1]
            for r in post_movie_conn.execute(
                "SELECT provider_id, url FROM deep_link_cache WHERE media_id = 'tmdb:movie:777' AND season_number = 0"
            ).fetchall()
        }
        assert "peacock" in movie_links
        assert movie_links.get("apple_tv", "").startswith("https://tv.apple.com/")
        post_movie_conn.close()
        assert (data_dir / "artwork_cache" / "w342" / "arrival_poster.jpg").exists()
        assert (data_dir / "artwork_cache" / "w780" / "arrival_backdrop.jpg").exists()

        browse_search.fill("")
        page.get_by_role("button", name="Search & YouTube").click()
        main.get_by_placeholder("Search any movie, TV series, or YouTube video…").fill("Horizon Station")
        main.get_by_role("button", name="Search Everything").click()
        main.get_by_text("Horizon Station").first.wait_for()

        # Verify SQLite immediately contains TV Series metadata, Season 1 episodes, Watchmode, and DTDD advisories
        post_tv_conn = sqlite3.connect(data_dir / "homehub.db")
        tv_row = post_tv_conn.execute(
            """
            SELECT number_of_seasons, content_rating, imdb_id, rating_reasons_json, watchmode_checked_at, dtdd_checked_at
            FROM media_items WHERE id = 'tmdb:tv:888'
            """
        ).fetchone()
        assert tv_row is not None
        assert tv_row[0] == 2
        assert tv_row[1] == "TV-14"
        assert tv_row[2] == "tt0000888"
        tv_reasons = json.loads(tv_row[3] or "[]")
        assert "Language" in tv_reasons
        assert "Horror / Intense" in tv_reasons
        assert bool(tv_row[4]) and bool(tv_row[5])
        tv_providers = {
            r[0]
            for r in post_tv_conn.execute(
                "SELECT provider_id FROM media_availability WHERE media_id = 'tmdb:tv:888'"
            ).fetchall()
        }
        assert "netflix" in tv_providers
        tv_links = {
            r[0]: r[1]
            for r in post_tv_conn.execute(
                "SELECT provider_id, url FROM deep_link_cache WHERE media_id = 'tmdb:tv:888' AND season_number = 0"
            ).fetchall()
        }
        assert tv_links.get("netflix", "").startswith("nflx://")
        tv_eps = post_tv_conn.execute(
            "SELECT name FROM episodes WHERE media_id = 'tmdb:tv:888' AND season_number = 1 ORDER BY episode_number ASC"
        ).fetchall()
        assert [r[0] for r in tv_eps] == ["Season 1 Premiere", "The Resonance (S1)"]
        post_tv_conn.close()
        assert (data_dir / "artwork_cache" / "w342" / "horizon_poster.jpg").exists()
        assert (data_dir / "artwork_cache" / "w780" / "horizon_backdrop.jpg").exists()

        # 7E. Windowed Numbered Pagination (far-left Previous, 1 ... current±3 ... last, far-right Next)
        page.get_by_role("button", name="Browse Movies").click()
        main.get_by_test_id("catalog-results-grid").wait_for()
        page_seed_conn = sqlite3.connect(data_dir / "homehub.db")
        for idx in range(56, 656):
            mid = f"tmdb:movie:{10000 + idx}"
            title = f"Alpha Reel {idx:03d}"
            page_seed_conn.execute(
                """
                INSERT INTO media_items(
                    id, tmdb_id, media_type, title, original_title, overview,
                    release_year, genres_json, rating, vote_count, popularity,
                    content_rating, rating_reasons_json, last_synced_at, created_at
                ) VALUES (?, ?, 'movie', ?, ?, ?, 2024, '["Drama"]', 7.0, 200, 10.0, 'PG-13', '[]', datetime('now'), datetime('now'))
                """,
                (mid, 10000 + idx, title, title, f"Test catalog movie {idx}"),
            )
            page_seed_conn.execute(
                """
                INSERT INTO media_availability(media_id, provider_id, region, offer_type, tmdb_link, updated_at)
                VALUES (?, 'netflix', 'US', 'flatrate', NULL, datetime('now'))
                """,
                (mid,),
            )
        page_seed_conn.commit()
        page_seed_conn.close()

        main.get_by_role("button", name="Refresh").click()
        bottom_pager.get_by_text("Showing 1–50 of 659 · Page 1 of 14").wait_for()

        prev_box = bottom_pager.get_by_role("button", name="Previous page").bounding_box()
        p1_box = bottom_pager.get_by_role("button", name="Page 1", exact=True).bounding_box()
        p14_box = bottom_pager.get_by_role("button", name="Page 14", exact=True).bounding_box()
        next_box = bottom_pager.get_by_role("button", name="Next page").bounding_box()
        assert prev_box and p1_box and p14_box and next_box
        assert prev_box["x"] < p1_box["x"] < p14_box["x"] < next_box["x"]

        # On 1440x900 viewport (~1012px container), radius=4 -> [1, 2, 3, 4, 5, ..., 14]
        p1_nums = [b.inner_text().strip() for b in bottom_pager.get_by_label("Pagination pages").get_by_role("button").all()]
        assert p1_nums == ["1", "2", "3", "4", "5", "14"]

        bottom_pager.get_by_role("button", name="Page 5", exact=True).click()
        bottom_pager.get_by_text("Showing 201–250 of 659 · Page 5 of 14").wait_for()
        bottom_pager.get_by_role("button", name="Page 8", exact=True).click()
        bottom_pager.get_by_text("Showing 351–400 of 659 · Page 8 of 14").wait_for()

        p8_nums = [b.inner_text().strip() for b in bottom_pager.get_by_label("Pagination pages").get_by_role("button").all()]
        assert p8_nums == ["1", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14"]
        expect(bottom_pager.get_by_text("…")).to_have_count(1)

        bottom_pager.get_by_role("button", name="Page 14", exact=True).click()
        bottom_pager.get_by_text("Showing 651–659 of 659 · Page 14 of 14").wait_for()
        p14_nums = [b.inner_text().strip() for b in bottom_pager.get_by_label("Pagination pages").get_by_role("button").all()]
        assert p14_nums == ["1", "10", "11", "12", "13", "14"]
        expect(bottom_pager.get_by_role("button", name="Next page")).to_be_disabled()

        # On 14 pages (< 20 pages threshold), -10 / +10 jump buttons stay hidden
        expect(bottom_pager.get_by_role("button", name="Back 10 pages")).to_have_count(0)
        expect(bottom_pager.get_by_role("button", name="Forward 10 pages")).to_have_count(0)

        bottom_pager.get_by_role("button", name="Page 1", exact=True).click()
        bottom_pager.get_by_text("Showing 1–50 of 659 · Page 1 of 14").wait_for()

        # Seed to 22 pages (1,059 items) -> -10 / +10 appear and sibling count adapts across 4 viewport widths
        big_seed_conn = sqlite3.connect(data_dir / "homehub.db")
        big_movies = [
            (f"tmdb:movie:{10000 + idx}", 10000 + idx, f"Alpha Reel {idx:04d}", f"Alpha Reel {idx:04d}", f"Test movie {idx}")
            for idx in range(656, 1056)
        ]
        big_seed_conn.executemany(
            """
            INSERT INTO media_items(
                id, tmdb_id, media_type, title, original_title, overview,
                release_year, genres_json, rating, vote_count, popularity,
                content_rating, rating_reasons_json, last_synced_at, created_at
            ) VALUES (?, ?, 'movie', ?, ?, ?, 2024, '["Drama"]', 7.0, 200, 10.0, 'PG-13', '[]', datetime('now'), datetime('now'))
            """,
            big_movies,
        )
        big_seed_conn.executemany(
            """
            INSERT INTO media_availability(media_id, provider_id, region, offer_type, tmdb_link, updated_at)
            VALUES (?, 'netflix', 'US', 'flatrate', NULL, datetime('now'))
            """,
            [(m[0],) for m in big_movies],
        )
        big_seed_conn.commit()
        big_seed_conn.close()

        main.get_by_role("button", name="Refresh").click()
        bottom_pager.get_by_text("Showing 1–50 of 1,059 · Page 1 of 22").wait_for()
        back10 = bottom_pager.get_by_role("button", name="Back 10 pages")
        fwd10 = bottom_pager.get_by_role("button", name="Forward 10 pages")
        back10.wait_for()
        fwd10.wait_for()
        expect(back10).to_be_disabled()

        # +10 jumps Page 1 -> Page 11; verify +/-4 on 1440px, +/-3 on 1150px, +/-5 on 1700px wide, +/-1 on 390px phone
        fwd10.click()
        bottom_pager.get_by_text("Showing 501–550 of 1,059 · Page 11 of 22").wait_for()
        p11_desktop = [b.inner_text().strip() for b in bottom_pager.get_by_label("Pagination pages").get_by_role("button").all()]
        assert p11_desktop == ["1", "7", "8", "9", "10", "11", "12", "13", "14", "15", "22"]
        expect(bottom_pager.get_by_text("…")).to_have_count(2)

        page.set_viewport_size({"width": 1150, "height": 800})
        page.wait_for_timeout(120)
        p11_laptop = [b.inner_text().strip() for b in bottom_pager.get_by_label("Pagination pages").get_by_role("button").all()]
        assert p11_laptop == ["1", "8", "9", "10", "11", "12", "13", "14", "22"]

        page.set_viewport_size({"width": 1700, "height": 900})
        page.wait_for_timeout(120)
        p11_wide = [b.inner_text().strip() for b in bottom_pager.get_by_label("Pagination pages").get_by_role("button").all()]
        assert p11_wide == ["1", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16", "22"]

        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(120)
        p11_phone = [b.inner_text().strip() for b in bottom_pager.get_by_label("Pagination pages").get_by_role("button").all()]
        assert p11_phone == ["1", "10", "11", "12", "22"]

        page.set_viewport_size({"width": 1440, "height": 900})
        page.wait_for_timeout(120)
        back10.click()
        bottom_pager.get_by_text("Showing 1–50 of 1,059 · Page 1 of 22").wait_for()
        bottom_pager.get_by_role("button", name="Page 22", exact=True).click()
        bottom_pager.get_by_text("Showing 1,051–1,059 of 1,059 · Page 22 of 22").wait_for()
        expect(fwd10).to_be_disabled()
        bottom_pager.get_by_role("button", name="Page 1", exact=True).click()
        bottom_pager.get_by_text("Showing 1–50 of 1,059 · Page 1 of 22").wait_for()

        # 7F. Date Night Two-Person Preference Matcher (Unwatched Filter, Overlap Priority, Roll Another, TV Scoping)
        main.get_by_role("button", name="Date Night").click()
        dn_panel = main.get_by_test_id("date-night-panel")
        dn_panel.wait_for()
        dn_panel.get_by_label("Person 1 Interests").fill("thriller")
        dn_panel.get_by_label("Person 2 Interests").fill("sci-fi")
        dn_panel.get_by_role("button", name="Find Something New (Movie)").click()

        # "Neon Horizon" (Thriller + Sci-Fi) was already played in Step 5 -> Unwatched Only skips it
        dn_winner = dn_panel.get_by_test_id("date-night-winner")
        dn_winner.wait_for()
        dn_winner.get_by_text("Best overlap across your preferences").wait_for()
        assert dn_winner.get_by_text("Neon Horizon").count() == 0

        # Allow already-watched titles -> "Neon Horizon" now matches both Person 1 and Person 2
        dn_panel.get_by_role("button", name="Unwatched Only (Something New)").click()
        dn_panel.get_by_role("button", name="Find Something New (Movie)").click()
        dn_winner.get_by_text("Neon Horizon").wait_for()
        dn_winner.get_by_text("Matched both partners' interests").wait_for()

        # Re-enable Unwatched Only & roll across multiple unwatched mutual matches without immediate repeats
        dn_panel.get_by_role("button", name="Include Already Watched").click()
        dn_panel.get_by_label("Person 1 Interests").fill("sci-fi")
        dn_panel.get_by_label("Person 2 Interests").fill("sci-fi")
        dn_panel.get_by_role("button", name="Find Something New (Movie)").click()
        dn_winner.get_by_text("Matched both partners' interests").wait_for()
        dn_winner.get_by_text("Random pick from 2 matches").wait_for()
        first_pick = dn_winner.locator("h3").inner_text().strip()
        assert first_pick in {"The Matrix", "Arrival Protocol"}

        with page.expect_response(
            lambda r: r.url.endswith("/api/catalog/date-night") and r.request.method == "POST" and r.status == 200
        ):
            dn_winner.get_by_role("button", name="Roll Another").click()
        expect(dn_winner.locator("h3")).not_to_have_text(first_pick)
        second_pick = dn_winner.locator("h3").inner_text().strip()
        assert second_pick in {"The Matrix", "Arrival Protocol"}
        assert second_pick != first_pick

        # Verify comma-separated interest inputs combining DTDD advisory ("nudity"), genre ("action"), decade ("90s"), and cloned thesaurus ("cyberpunk" -> "hacker")
        dn_panel.get_by_label("Person 1 Interests").fill("nudity, action")
        dn_panel.get_by_label("Person 2 Interests").fill("cyberpunk, 90s")
        dn_panel.get_by_role("button", name="Find Something New (Movie)").click()
        dn_winner.get_by_text("The Matrix").wait_for()
        dn_winner.get_by_text("Person 1: nudity, action").wait_for()
        dn_winner.get_by_text("Person 2: cyberpunk, 90s").wait_for()

        # Switch to Browse TV Shows -> open Date Night -> interests persist via localStorage and pick stays strictly scoped to TV shows ("abnormal" -> thesaurus "anomalous")
        page.get_by_role("button", name="Browse TV Shows").click()
        main.get_by_role("button", name="Date Night").click()
        expect(dn_panel.get_by_label("Person 1 Interests")).to_have_value("nudity, action")
        expect(dn_panel.get_by_label("Person 2 Interests")).to_have_value("cyberpunk, 90s")
        dn_panel.get_by_label("Person 1 Interests").fill("abnormal")
        dn_panel.get_by_label("Person 2 Interests").fill("warp")
        dn_panel.get_by_role("button", name="Find Something New (TV)").click()
        dn_winner.get_by_text("Horizon Station").wait_for()
        dn_winner.get_by_text("Matched both partners' interests").wait_for()
        dn_winner.get_by_text("Person 1: abnormal").wait_for()

        # Verify Date Night History recorded Movie rolls with Watched badge & 1-click Watchlist toggle
        page.get_by_role("button", name="Browse Movies").click()
        main.get_by_role("button", name="Date Night").click()
        dn_history = dn_panel.get_by_test_id("date-night-history")
        dn_history.wait_for()
        neon_row = dn_history.get_by_test_id("date-night-history-item").filter(has_text="Neon Horizon")
        neon_row.wait_for()
        neon_row.get_by_text("Watched", exact=True).wait_for()
        neon_row.get_by_role("button", name="Toggle Watchlist for Neon Horizon").click()
        neon_row.get_by_text("In Watchlist").wait_for()

        # Filtering Browse Movies by Watchlist shows "Neon Horizon" immediately after saving from Date Night History
        main.get_by_role("button", name="Watchlist", exact=True).click()
        main.get_by_test_id("catalog-results-grid").get_by_text("Neon Horizon").wait_for()
        expect(main.get_by_test_id("catalog-results-grid").get_by_text("The Matrix")).to_have_count(0)
        main.get_by_role("button", name="Watchlist", exact=True).click()

        # Switch back to Browse TV Shows -> save "Horizon Station" from Date Night History -> verify SQLite persistence & Clear History
        page.get_by_role("button", name="Browse TV Shows").click()
        main.get_by_role("button", name="Date Night").click()
        dn_history.get_by_text("Horizon Station").wait_for()
        hs_row = dn_history.get_by_test_id("date-night-history-item").filter(has_text="Horizon Station")
        hs_row.get_by_role("button", name="Toggle Watchlist for Horizon Station").click()
        hs_row.get_by_text("In Watchlist").wait_for()
        hs_row.get_by_role("button", name="Open Horizon Station").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_text("Horizon Station").wait_for()
        dialog.get_by_text("In Watchlist").wait_for()
        dialog.get_by_text("Play via Netflix").wait_for()
        dialog.get_by_role("button", name="Close modal").click()
        dn_history.get_by_role("button", name="Clear Date Night History").click()
        expect(dn_history.get_by_test_id("date-night-history-item")).to_have_count(0)
        dn_panel.get_by_role("button", name="Close Date Night panel").click()

        # 7G. Device-Unique Whole-DB Saved Random Sorting (persists across pages/reloads, released on leave, regenerated on re-select)
        page.get_by_role("button", name="Browse Movies").click()
        main.get_by_test_id("catalog-pagination-bottom").get_by_text("Showing 1–50 of 1,059 · Page 1 of 22").wait_for()

        with page.expect_response(
            lambda r: r.url.endswith("/api/catalog/random-sort") and r.request.method == "POST" and r.status == 200
        ), page.expect_response(
            lambda r: "/api/catalog/browse" in r.url and "sort_by=random" in r.url and r.status == 200
        ):
            main.get_by_label("Sort catalog").click()
            page.get_by_role("option", name="Sort: Random Shuffle").click()
        page.wait_for_timeout(80)

        def _card_titles(target_page) -> list[str]:
            return [
                el.inner_text().strip()
                for el in target_page.locator("main").get_by_test_id("catalog-results-grid").locator("div.line-clamp-2").all()
            ]

        rand1_p1 = _card_titles(page)
        assert len(rand1_p1) == 50

        # Saved permutation covers the ENTIRE media_items DB (movies + TV shows) strictly for Device 1
        rand_conn = sqlite3.connect(data_dir / "homehub.db")
        total_media_rows = rand_conn.execute("SELECT COUNT(*) FROM media_items").fetchone()[0]
        assert rand_conn.execute("SELECT COUNT(*) FROM random_sort_orders").fetchone()[0] == total_media_rows
        assert rand_conn.execute("SELECT COUNT(DISTINCT client_id) FROM random_sort_orders").fetchone()[0] == 1
        rand_conn.close()

        # Page 2 has disjoint shuffled entries, and switching tabs + reloading preserves Page 1 identically
        with page.expect_response(lambda r: "/api/catalog/browse" in r.url and "offset=50" in r.url and r.status == 200):
            main.get_by_test_id("catalog-pagination-bottom").get_by_role("button", name="Page 2", exact=True).click()
        main.get_by_test_id("catalog-pagination-bottom").get_by_text("Showing 51–100 of 1,059 · Page 2 of 22").wait_for()
        rand1_p2 = _card_titles(page)
        assert len(rand1_p2) == 50
        assert set(rand1_p1).isdisjoint(set(rand1_p2))

        with page.expect_response(lambda r: "/api/catalog/browse" in r.url and "offset=" not in r.url and r.status == 200):
            main.get_by_test_id("catalog-pagination-bottom").get_by_role("button", name="Page 1", exact=True).click()
        main.get_by_test_id("catalog-pagination-bottom").get_by_text("Showing 1–50 of 1,059 · Page 1 of 22").wait_for()
        assert _card_titles(page) == rand1_p1

        page.get_by_role("button", name="Browse TV Shows").click()
        assert "Sort: Random Shuffle" in main.get_by_label("Sort catalog").inner_text()
        page.reload(wait_until="networkidle")
        page.get_by_role("button", name="Browse Movies").click()
        main.get_by_test_id("catalog-results-grid").wait_for()
        assert "Sort: Random Shuffle" in main.get_by_label("Sort catalog").inner_text()
        assert _card_titles(page) == rand1_p1

        # Separate client device gets its own independent sort & unique random permutation
        other_ctx = browser.new_context(viewport={"width": 1280, "height": 800})
        other_page = other_ctx.new_page()
        other_page.goto(base_url, wait_until="networkidle")
        assert "Sort: Alphabetical (A–Z)" in other_page.get_by_label("Sort catalog").inner_text()

        with other_page.expect_response(
            lambda r: r.url.endswith("/api/catalog/random-sort") and r.request.method == "POST" and r.status == 200
        ), other_page.expect_response(
            lambda r: "/api/catalog/browse" in r.url and "sort_by=random" in r.url and r.status == 200
        ):
            other_page.get_by_label("Sort catalog").click()
            other_page.get_by_role("option", name="Sort: Random Shuffle").click()
        other_page.wait_for_timeout(80)
        rand2_p1 = _card_titles(other_page)
        assert len(rand2_p1) == 50
        assert rand2_p1 != rand1_p1

        rand_conn = sqlite3.connect(data_dir / "homehub.db")
        assert rand_conn.execute("SELECT COUNT(DISTINCT client_id) FROM random_sort_orders").fetchone()[0] == 2
        rand_conn.close()

        # Exchanging Random for any other sort immediately releases ONLY Device 1's saved order in SQLite
        with page.expect_response(
            lambda r: "/api/catalog/random-sort" in r.url and r.request.method == "DELETE" and r.status == 200
        ):
            main.get_by_label("Sort catalog").click()
            page.get_by_role("option", name="Sort: Alphabetical (A–Z)").click()
        page.wait_for_timeout(100)

        rand_conn = sqlite3.connect(data_dir / "homehub.db")
        assert rand_conn.execute("SELECT COUNT(DISTINCT client_id) FROM random_sort_orders").fetchone()[0] == 1
        assert rand_conn.execute("SELECT COUNT(*) FROM random_sort_orders").fetchone()[0] == total_media_rows
        rand_conn.close()

        # Device 2's saved random order survives untouched across reloads even after Device 1 released hers
        other_page.reload(wait_until="networkidle")
        other_page.locator("main").get_by_test_id("catalog-results-grid").wait_for()
        assert _card_titles(other_page) == rand2_p1
        with other_page.expect_response(
            lambda r: "/api/catalog/random-sort" in r.url and r.request.method == "DELETE" and r.status == 200
        ):
            other_page.get_by_label("Sort catalog").click()
            other_page.get_by_role("option", name="Sort: Alphabetical (A–Z)").click()
        other_ctx.close()

        # Re-selecting Random on Device 1 completely regenerates a brand-new full-DB permutation
        with page.expect_response(
            lambda r: r.url.endswith("/api/catalog/random-sort") and r.request.method == "POST" and r.status == 200
        ), page.expect_response(
            lambda r: "/api/catalog/browse" in r.url and "sort_by=random" in r.url and r.status == 200
        ):
            main.get_by_label("Sort catalog").click()
            page.get_by_role("option", name="Sort: Random Shuffle").click()
        page.wait_for_timeout(80)
        regen_p1 = _card_titles(page)
        assert len(regen_p1) == 50
        assert regen_p1 != rand1_p1

        with page.expect_response(
            lambda r: "/api/catalog/random-sort" in r.url and r.request.method == "DELETE" and r.status == 200
        ):
            main.get_by_label("Sort catalog").click()
            page.get_by_role("option", name="Sort: Alphabetical (A–Z)").click()

        rand_conn = sqlite3.connect(data_dir / "homehub.db")
        assert rand_conn.execute("SELECT COUNT(*) FROM random_sort_orders").fetchone()[0] == 0
        rand_conn.close()

        # 8. Live Status Page & Disconnect/Reconnect Recovery
        # Simulate transient connection drop on Living Room 4K -> trigger reconnect in Live Status
        adapter.devices["atv-living-4k"].connected = False
        e2e_env["hub_app"].state.hub.devices._snapshots["atv-living-4k"].connected = False
        page.get_by_role("button", name="Live Status").click()
        main.get_by_text("Live Apple TV Status").wait_for()
        main.get_by_text("Living Room Apple TV 4K").wait_for()
        main.get_by_text("Bedroom Apple TV HD").wait_for()
        main.get_by_role("button", name="Reconnect").click()
        page.wait_for_timeout(200)
        assert adapter.devices["atv-living-4k"].connected is True

        # 9. Simultaneous Two-Client Multi-Room Control (desktop + separate phone browser context)
        page.get_by_label("Active Apple TV selector").click()
        page.get_by_role("option", name="Living Room Apple TV 4K").click()

        phone_ctx = browser.new_context(viewport={"width": 390, "height": 844})
        phone_page = phone_ctx.new_page()
        phone_page.goto(base_url, wait_until="networkidle")
        assert "Sort: Alphabetical (A–Z)" in phone_page.get_by_label("Sort catalog").inner_text()
        phone_page.get_by_label("Active Apple TV selector").click()
        phone_page.get_by_role("option", name="Bedroom Apple TV HD").click()
        phone_page.get_by_label("Mobile navigation").get_by_role("button", name="Remote").click()
        phone_pad = phone_page.locator("main").get_by_test_id("remote-button-pad")
        phone_pad.wait_for()
        with phone_page.expect_response(lambda r: "/api/remote/atv-bedroom-hd/button" in r.url and r.status == 200):
            phone_pad.get_by_role("button", name="Down").click()

        # Desktop client must stay locked to Living Room Apple TV 4K without being hijacked by phone
        assert "Living Room Apple TV 4K" in (page.get_by_label("Active Apple TV selector").inner_text())
        assert "Bedroom Apple TV HD" in (phone_page.get_by_label("Active Apple TV selector").inner_text())
        main.get_by_text("1 controller").first.wait_for()
        with page.expect_response(lambda r: "/api/remote/atv-living-4k/button" in r.url and r.status == 200):
            pinned_remote.get_by_test_id("remote-button-pad").get_by_role("button", name="Select").click()
        assert any(
            c.get("type") == "button" and c.get("button") == "down"
            for c in adapter.devices["atv-bedroom-hd"].command_log
        )
        assert any(
            c.get("type") == "button" and c.get("button") == "select"
            for c in adapter.devices["atv-living-4k"].command_log
        )
        phone_ctx.close()

        # 10. Mobile Responsive View (390x844): Remote tab defaults to Buttons & toggles to Touchpad cleanly
        page.set_viewport_size({"width": 390, "height": 844})
        assert not pinned_remote.is_visible(), "Desktop sidebar must hide cleanly on mobile"
        mobile_nav = page.get_by_label("Mobile navigation")
        assert mobile_nav.is_visible()
        mobile_nav.get_by_role("button", name="Remote").click()
        main.get_by_test_id("remote-button-pad").wait_for()
        main.get_by_role("button", name="Touchpad").click()
        main.get_by_test_id("remote-touchpad-surface").wait_for()

        browser.close()


def _wait_for_role(base_url: str, expected_role: str, timeout_sec: float = 6.0) -> dict:
    deadline = time.time() + timeout_sec
    last: dict = {}
    with httpx.Client() as client:
        while time.time() < deadline:
            try:
                r = client.get(f"{base_url}/api/health", timeout=1.0)
                if r.status_code == 200:
                    last = r.json()
                    if last.get("role") == expected_role:
                        return last
            except Exception:
                pass
            time.sleep(0.1)
    raise AssertionError(f"Timed out waiting for {base_url} role={expected_role!r}; last={last}")


def test_active_standby_ha_failover_and_browser_recovery(tmp_path) -> None:
    """Realistic two-node HA E2E: standby redirect, 503 unavailable, LAN-witness outage guard, failover, split-brain & browser recovery."""
    port_a = _find_free_port()
    port_b = _find_free_port()
    url_a = f"http://127.0.0.1:{port_a}"
    url_b = f"http://127.0.0.1:{port_b}"

    dir_a = tmp_path / "node_a_default"
    dir_b = tmp_path / "node_b_secondary"
    witness_state = {"a": True, "b": True}

    def make_node_a(*, initial_role: str = "auto"):
        cfg = Settings(
            host="127.0.0.1",
            port=port_a,
            data_dir=dir_a,
            mock_mode=True,
            mock_start_paired=True,
            sync_enabled=False,
            peer_url=url_b,
            public_url=url_a,
            is_default_host=True,
            cluster_initial_role=initial_role,
            failover_enabled=True,
            failover_poll_interval_sec=0.12,
            failover_miss_threshold=3,
            failover_non_default_wait_sec=0.45,
            failover_cooldown_sec=0.25,
            failover_probe_timeout_sec=0.8,
            lan_witness_enabled=True,
            mdns_alias="",
        )
        app = create_app(settings=cfg, adapter=MockAppleTVAdapter(start_paired=True), witness_probe=lambda: witness_state["a"])
        return app, _ThreadedUvicorn(app, "127.0.0.1", port_a)

    def make_node_b(*, initial_role: str = "auto"):
        cfg = Settings(
            host="127.0.0.1",
            port=port_b,
            data_dir=dir_b,
            mock_mode=True,
            mock_start_paired=True,
            sync_enabled=False,
            peer_url=url_a,
            public_url=url_b,
            is_default_host=False,
            cluster_initial_role=initial_role,
            failover_enabled=True,
            failover_poll_interval_sec=0.12,
            failover_miss_threshold=3,
            failover_non_default_wait_sec=0.45,
            failover_cooldown_sec=0.25,
            failover_probe_timeout_sec=0.8,
            lan_witness_enabled=True,
            mdns_alias="",
        )
        app = create_app(settings=cfg, adapter=MockAppleTVAdapter(start_paired=True), witness_probe=lambda: witness_state["b"])
        return app, _ThreadedUvicorn(app, "127.0.0.1", port_b)

    app_a, srv_a = make_node_a()
    app_b, srv_b = make_node_b()
    srv_a.start()
    try:
        # 1. Default host (Node A) starts ACTIVE immediately; Secondary (Node B) joins calmly in STANDBY
        health_a = _wait_for_role(url_a, "active")
        assert health_a["is_default"] is True
        assert json.loads((dir_a / "role.json").read_text())["role"] == "active"

        srv_b.start()
        health_b = _wait_for_role(url_b, "standby")
        assert health_b["peer_role"] == "active"
        assert json.loads((dir_b / "role.json").read_text())["role"] == "standby"

        # 2. Standby redirects GET (302), POST (307), strips protocol-relative open redirects, and exposes LAN-only /api/health CORS
        with httpx.Client(follow_redirects=False) as client:
            r_get = client.get(f"{url_b}/?tab=setup")
            assert r_get.status_code == 302
            assert r_get.headers["location"] == f"{url_a}/?tab=setup"

            r_post = client.post(f"{url_b}/api/devices/scan", json={})
            assert r_post.status_code == 307
            assert r_post.headers["location"] == f"{url_a}/api/devices/scan"

            r_open = client.get(f"{url_b}//evil.attacker.com/phish")
            assert r_open.status_code == 302
            assert r_open.headers["location"].startswith(f"{url_a}/")
            assert "evil.attacker.com" in r_open.headers["location"]
            assert not r_open.headers["location"].startswith("http://evil.attacker.com")

            r_cors_ok = client.get(f"{url_a}/api/health", headers={"Origin": url_b})
            assert r_cors_ok.headers.get("access-control-allow-origin") == url_b

            r_cors_bad = client.get(f"{url_a}/api/health", headers={"Origin": "https://evil.attacker.com"})
            assert "access-control-allow-origin" not in r_cors_bad.headers

        # 3. Router outage / LAN Witness Guard: Node B MUST NOT promote when LAN witness fails; returns 503 HTML & JSON
        witness_state["b"] = False
        srv_a.stop()
        time.sleep(0.9)

        with httpx.Client(follow_redirects=False) as client:
            hb_outage = client.get(f"{url_b}/api/health").json()
            assert hb_outage["role"] == "standby", "Standby must NOT promote during router/LAN witness outage"
            assert hb_outage["lan_witness_ok"] is False

            r_503_html = client.get(f"{url_b}/")
            assert r_503_html.status_code == 503
            assert "AppleTV-HomeHub Unavailable" in r_503_html.text

            r_503_api = client.get(f"{url_b}/api/devices")
            assert r_503_api.status_code == 503

        # 4. Router recovers while Default (Node A) is still down -> Node B waits non-default window, then promotes to ACTIVE
        witness_state["b"] = True
        health_b_promoted = _wait_for_role(url_b, "active", timeout_sec=5.0)
        assert health_b_promoted["active"] is True
        assert json.loads((dir_b / "role.json").read_text())["role"] == "active"

        # 5. Default host (Node A) comes back online -> sees Node B is ACTIVE, joins calmly in STANDBY (no steal-back!)
        app_a, srv_a = make_node_a()
        srv_a.start()
        health_a_back = _wait_for_role(url_a, "standby", timeout_sec=5.0)
        assert health_a_back["peer_role"] == "active"
        with httpx.Client(follow_redirects=False) as client:
            r_redir = client.get(f"{url_a}/")
            assert r_redir.status_code == 302
            assert r_redir.headers["location"] == f"{url_b}/"

        # 6. Browser E2E: visiting Standby (Node A) lands on Active (Node B), shows Cluster card, and handoff auto-switches open tab!
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url_a, wait_until="networkidle")
            assert page.url.startswith(url_b), f"Expected browser redirect to {url_b}, got {page.url}"

            page.get_by_role("button", name="Setup", exact=True).click()
            page.locator("main").get_by_text("Standby Peer:").wait_for()
            handoff_btn = page.locator("main").get_by_role("button", name="Hand Off to Peer")
            handoff_btn.wait_for()
            handoff_btn.click()

            # Wait for Node A to promote to active and the open browser tab to automatically migrate back to Node A!
            _wait_for_role(url_a, "active", timeout_sec=6.0)
            _wait_for_role(url_b, "standby", timeout_sec=6.0)
            page.wait_for_url(f"{url_a}/**", timeout=8000)
            assert page.url.startswith(url_a)
            browser.close()

        # 7. Split-Brain Healing: force Node B active alongside Default Node A -> Node B automatically yields to standby
        import asyncio

        loop = asyncio.new_event_loop()
        try:
            # Trigger promotion directly via Node B's event loop by restarting Node B forced active
            srv_b.stop()
            app_b, srv_b = make_node_b(initial_role="active")
            srv_b.start()
            _wait_for_role(url_b, "standby", timeout_sec=5.0)
            assert _wait_for_role(url_a, "active", timeout_sec=2.0)["active"] is True
        finally:
            loop.close()
    finally:
        srv_b.stop()
        srv_a.stop()


def test_multi_node_n_instance_cluster_failover_and_targeted_handoff(tmp_path) -> None:
    """Realistic 3-node (1..N scalable) cluster E2E: shared cluster_peers auto-skips self, ranked standby failover, and targeted handoff."""
    import os
    import socket
    import subprocess
    import sys

    port_a = _find_free_port()
    port_b = _find_free_port()
    port_c = _find_free_port()
    url_a = f"http://127.0.0.1:{port_a}"
    url_b = f"http://127.0.0.1:{port_b}"
    url_c = f"http://127.0.0.1:{port_c}"
    shared_peers = f"{url_a},{url_b},{url_c}"

    def make_node(port: int, prio: int, name: str):
        cfg = Settings(
            host="127.0.0.1",
            port=port,
            data_dir=tmp_path / name,
            mock_mode=True,
            mock_start_paired=True,
            sync_enabled=False,
            cluster_peers=shared_peers,
            public_url=f"http://127.0.0.1:{port}",
            node_priority=prio,
            is_default_host=(prio <= 10),
            cluster_initial_role="auto",
            failover_enabled=True,
            failover_poll_interval_sec=0.12,
            failover_miss_threshold=3,
            failover_non_default_wait_sec=0.4,
            failover_rank_delay_sec=1.5,
            failover_cooldown_sec=0.2,
            failover_probe_timeout_sec=0.8,
            lan_witness_enabled=True,
            mdns_alias="",
        )
        app = create_app(settings=cfg, adapter=MockAppleTVAdapter(start_paired=True), witness_probe=lambda: True)
        return app, _ThreadedUvicorn(app, "127.0.0.1", port)

    _, srv_a = make_node(port_a, 10, "node_1")
    _, srv_b = make_node(port_b, 20, "node_2")
    _, srv_c = make_node(port_c, 30, "node_3")
    srv_a.start()
    try:
        ha = _wait_for_role(url_a, "active")
        assert ha["node_count"] == 3
        assert len(ha["peers"]) == 2, "Shared cluster_peers list must automatically skip self"

        srv_b.start()
        srv_c.start()
        hb = _wait_for_role(url_b, "standby")
        hc = _wait_for_role(url_c, "standby")
        assert hb["node_count"] == 3
        assert hc["node_count"] == 3

        with httpx.Client(follow_redirects=False) as client:
            r_c = client.get(f"{url_c}/")
            assert r_c.status_code == 302
            assert r_c.headers["location"] == f"{url_a}/"

        # Stop Node A -> Rank 0 standby (Node B, priority 20) promotes cleanly while Rank 1 (Node C, priority 30) stays standby
        srv_a.stop()
        hb_active = _wait_for_role(url_b, "active", timeout_sec=6.0)
        assert hb_active["active"] is True
        time.sleep(0.45)
        assert _wait_for_role(url_c, "standby", timeout_sec=2.0)["role"] == "standby"

        with httpx.Client(follow_redirects=False) as client:
            r_c2 = client.get(f"{url_c}/?view=tv")
            assert r_c2.status_code == 302
            assert r_c2.headers["location"] == f"{url_b}/?view=tv"

        # Open Node B Setup UI in Chromium, inspect 3-node cluster cards, and trigger targeted Hand Off to Node C
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.goto(url_b, wait_until="networkidle")
            page.get_by_role("button", name="Setup", exact=True).click()
            main = page.locator("main")
            main.get_by_text("3 nodes configured").wait_for()
            node_c_card = main.get_by_test_id("cluster-peer-card").filter(has_text=url_c)
            node_c_card.get_by_role("button", name="Hand Off Here").click()

            _wait_for_role(url_c, "active", timeout_sec=6.0)
            _wait_for_role(url_b, "standby", timeout_sec=6.0)
            page.wait_for_url(f"{url_c}/**", timeout=8000)
            assert page.url.startswith(url_c)
            browser.close()

        # Verify deploy/sync_db.py parses multi-peer HOMEHUB_SYNC_PEERS cleanly, filters self, and prints all peers
        own_host = socket.gethostname()
        env_copy = os.environ.copy()
        env_copy["XDG_CONFIG_HOME"] = str(tmp_path / "xdg_isolated")
        env_copy["HOMEHUB_DATA_DIR"] = str(tmp_path / "sync_cli_test")
        env_copy["HOMEHUB_SYNC_PEERS"] = f"alice@{own_host}.local,alice@node2.example.local,bob@node3.example.local"
        env_copy.pop("HOMEHUB_SYNC_PEER", None)
        proc = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parents[2] / "deploy" / "sync_db.py"), "status"],
            env=env_copy,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0
        assert "Sync peer [1]:   alice@node2.example.local" in proc.stdout
        assert "Sync peer [2]:   bob@node3.example.local" in proc.stdout
        assert f"alice@{own_host}.local" not in proc.stdout
    finally:
        srv_c.stop()
        srv_b.stop()
        srv_a.stop()


def test_max_throughput_adaptive_rate_limiters_and_quota_reserve(tmp_path) -> None:
    """Verify Watchmode header-driven quota reserve, DTDD 429 AIMD backoff, concurrent TMDB batching, and iTunes pre-caching."""
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    mock_api = FastAPI()
    state = {"wm_remaining": 44, "dtdd_calls": 0, "itunes_calls": 0}

    @mock_api.get("/watchmode/search/")
    async def wm_search(search_value: str = ""):
        state["wm_remaining"] = max(0, state["wm_remaining"] - 1)
        return JSONResponse(
            {"title_results": [{"id": int(search_value) + 9000}]},
            headers={
                "X-Account-Quota": "2500",
                "X-Account-Quota-Used": str(2500 - state["wm_remaining"]),
                "X-RateLimit-Remaining": str(state["wm_remaining"]),
            },
        )

    @mock_api.get("/watchmode/title/{wm_id}/sources/")
    async def wm_sources(wm_id: int):
        state["wm_remaining"] = max(0, state["wm_remaining"] - 1)
        return JSONResponse(
            [{"source_id": 203, "type": "sub", "tvos_url": f"nflx://www.netflix.com/title/{wm_id}"}],
            headers={
                "X-Account-Quota": "2500",
                "X-Account-Quota-Used": str(2500 - state["wm_remaining"]),
                "X-RateLimit-Remaining": str(state["wm_remaining"]),
            },
        )

    @mock_api.get("/dtdd/dddsearch")
    async def dtdd_search():
        state["dtdd_calls"] += 1
        if state["dtdd_calls"] == 2:
            return JSONResponse({"error": "slow down"}, status_code=429, headers={"Retry-After": "1"})
        return {"items": [{"id": 501, "imdbId": "tt100001", "name": "Speed Test 1", "releaseYear": 2024}]}

    @mock_api.get("/dtdd/media/{item_id}")
    async def dtdd_media(item_id: int):
        return {
            "topicItemStats": [
                {"yesSum": 10, "noSum": 1, "topic": {"name": "Is there profanity?", "TopicCategory": {"name": "Language"}}}
            ]
        }

    @mock_api.get("/itunes/search")
    async def itunes_search(term: str = ""):
        state["itunes_calls"] += 1
        slug = term.lower().replace(" ", "-")
        return {"results": [{"trackName": term, "releaseDate": "2024-01-01", "trackViewUrl": f"https://tv.apple.com/us/movie/{slug}/umc.cmc.123"}]}

    up_port = _find_free_port()
    hub_port = _find_free_port()
    up_srv = _ThreadedUvicorn(mock_api, "127.0.0.1", up_port)
    up_srv.start()

    data_dir = tmp_path / "sync_limits_data"
    cfg = Settings(
        host="127.0.0.1",
        port=hub_port,
        data_dir=data_dir,
        mock_mode=True,
        sync_enabled=False,
        failover_enabled=False,
        watchmode_base_url=f"http://127.0.0.1:{up_port}/watchmode",
        dtdd_base_url=f"http://127.0.0.1:{up_port}/dtdd",
        itunes_base_url=f"http://127.0.0.1:{up_port}/itunes",
        watchmode_max_rps=50.0,
        watchmode_concurrency=1,
        watchmode_reserve_credits=40,
        dtdd_max_rps=8.0,
        dtdd_concurrency=1,
        itunes_max_rps=20.0,
        mdns_alias="",
    )
    hub_app = create_app(settings=cfg, adapter=MockAppleTVAdapter(start_paired=True))
    hub_srv = _ThreadedUvicorn(hub_app, "127.0.0.1", hub_port)
    hub_srv.start()
    base = f"http://127.0.0.1:{hub_port}"

    try:
        # Seed 5 movies (Watchmode starts with 44 credits & 40 reserve -> background batch must stop after 2 titles = 4 credits!)
        conn = sqlite3.connect(data_dir / "homehub.db")
        for i in range(1, 6):
            mid = f"tmdb:movie:{100 + i}"
            conn.execute(
                """
                INSERT INTO media_items(
                    id, tmdb_id, media_type, title, original_title, overview,
                    release_year, genres_json, rating, vote_count, popularity,
                    content_rating, rating_reasons_json, imdb_id, last_synced_at, created_at
                ) VALUES (?, ?, 'movie', ?, ?, 'Test', 2024, '["Action"]', 8.0, 500, ?, 'PG-13', '[]', ?, datetime('now'), datetime('now'))
                """,
                (mid, 100 + i, f"Speed Test {i}", f"Speed Test {i}", 100.0 - i, f"tt10000{i}"),
            )
            conn.execute(
                "INSERT INTO media_availability(media_id, provider_id, region, offer_type, updated_at) VALUES (?, 'peacock', 'US', 'flatrate', datetime('now'))",
                (mid,),
            )
        conn.commit()
        conn.close()

        with httpx.Client() as client:
            client.put(
                f"{base}/api/settings",
                json={"watchmode_api_key": "wm-key-test", "dtdd_api_key": "dtdd-key-test"},
            ).raise_for_status()

            # 1. Background Watchmode batch respects live X-Account-Quota headers and halts at 40-credit interactive reserve
            wm_res = client.post(f"{base}/api/catalog/sync/watch-links?limit=10&background=true").json()
            assert wm_res["titles_checked"] == 2
            wm_lim = wm_res["status"]["limiters"]["watchmode"]
            assert wm_lim["quota_limit"] == 2500
            assert wm_lim["quota_remaining"] == 40
            assert wm_lim["background_allowed"] is False

            # 2. DTDD 429 Retry-After halves current_rps via AIMD and sets blocked_until
            dtdd_res = client.post(f"{base}/api/catalog/sync/advisories?limit=5").json()
            assert dtdd_res["titles_checked"] == 1
            dtdd_lim = dtdd_res["status"]["limiters"]["dtdd"]
            assert dtdd_lim["rate_limits_hit"] >= 1
            assert dtdd_lim["current_rps"] == 4.0  # halved from 8.0 via AIMD!
            assert dtdd_lim["blocked_until"] != ""

            # 3. Interactive movie detail load MUST NOT hang during 429 cooldown AND MUST NOT deadlock after cooldown expires!
            t_detail_blocked = time.monotonic()
            detail_during_block = client.get(f"{base}/api/catalog/media/tmdb:movie:103", timeout=4.0)
            assert detail_during_block.status_code == 200
            assert detail_during_block.json()["item"]["title"] == "Speed Test 3"
            assert (time.monotonic() - t_detail_blocked) < 2.5

            time.sleep(1.2)
            # Run post-cooldown calls (must not spin forever inside AsyncRateLimiter after _blocked_until_mono expires!)
            post_cooldown_dtdd = client.post(f"{base}/api/catalog/sync/advisories?limit=5", timeout=5.0)
            assert post_cooldown_dtdd.status_code == 200
            detail_after_cooldown = client.get(f"{base}/api/catalog/media/tmdb:movie:104", timeout=4.0)
            assert detail_after_cooldown.status_code == 200
            assert detail_after_cooldown.json()["item"]["title"] == "Speed Test 4"

            # 4. Apple iTunes background pre-cache resolves Apple TV Hub links for Peacock titles
            it_res = client.post(f"{base}/api/catalog/sync/itunes?limit=3").json()
            assert it_res["titles_checked"] == 3
            assert it_res["links_saved"] == 3
            assert it_res["status"]["catalog"]["itunes_checked"] == 3
    finally:
        hub_srv.stop()
        up_srv.stop()
