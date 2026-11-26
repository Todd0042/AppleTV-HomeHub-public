"""Zero-key YouTube search adapter returning playable tvOS deep-link video metadata."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_YT_INITIAL_DATA_RE = re.compile(r"var\s+ytInitialData\s*=\s*(\{.*?\});\s*</script>", re.DOTALL)


def _walk_video_renderers(node: Any, out: list[dict[str, Any]], limit: int) -> None:
    if len(out) >= limit:
        return
    if isinstance(node, dict):
        vr = node.get("videoRenderer")
        if vr and isinstance(vr, dict) and vr.get("videoId"):
            title_runs = vr.get("title", {}).get("runs") or []
            title = "".join(r.get("text", "") for r in title_runs) or vr.get("title", {}).get("simpleText", "")
            channel_runs = vr.get("ownerText", {}).get("runs") or vr.get("longBylineText", {}).get("runs") or []
            channel = "".join(r.get("text", "") for r in channel_runs)
            duration = (
                vr.get("lengthText", {}).get("simpleText")
                or vr.get("lengthText", {}).get("accessibility", {}).get("accessibilityData", {}).get("label")
                or ""
            )
            views = vr.get("shortViewCountText", {}).get("simpleText") or ""
            thumbs = vr.get("thumbnail", {}).get("thumbnails") or []
            thumb_url = thumbs[-1]["url"] if thumbs else ""
            if thumb_url.startswith("//"):
                thumb_url = "https:" + thumb_url

            video_id = vr["videoId"]
            out.append(
                {
                    "video_id": video_id,
                    "title": title,
                    "channel": channel,
                    "duration": duration,
                    "views": views,
                    "thumbnail": thumb_url,
                    "deep_link_url": f"youtube://watch?v={video_id}",
                }
            )
            return
        for val in node.values():
            _walk_video_renderers(val, out, limit)
    elif isinstance(node, list):
        for item in node:
            _walk_video_renderers(item, out, limit)


class YouTubeSearchClient:
    """Searches YouTube via public web search JSON without requiring an API key."""

    def __init__(self, base_url: str = "https://www.youtube.com") -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(
            timeout=12.0,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def search(self, query: str, limit: int = 18) -> list[dict[str, Any]]:
        clean = query.strip()
        if not clean:
            return []
        resp = await self._client.get(f"{self.base_url}/results", params={"search_query": clean})
        resp.raise_for_status()

        # Allow local mock test endpoints returning clean JSON directly
        content_type = resp.headers.get("content-type", "")
        if "application/json" in content_type:
            payload = resp.json()
            if isinstance(payload, dict) and "items" in payload:
                return payload["items"][:limit]

        match = _YT_INITIAL_DATA_RE.search(resp.text)
        if not match:
            logger.warning("ytInitialData marker not found in YouTube response")
            return []

        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            logger.warning("Failed to parse ytInitialData JSON: %s", exc)
            return []

        results: list[dict[str, Any]] = []
        _walk_video_renderers(data, results, limit)
        return results
