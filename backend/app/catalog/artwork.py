"""Bounded local disk artwork cache for TMDB posters, backdrops, and episode stills."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

_SAFE_SIZE_RE = re.compile(r"^(w185|w300|w342|w500|w780|original)$")
_SAFE_FILE_RE = re.compile(r"^[A-Za-z0-9_.-]+\.(jpg|jpeg|png|webp)$")


class ArtworkCache:
    """Stores and serves cached poster/still images on local disk with bounded capacity."""

    def __init__(self, cache_dir: Path, image_base_url: str, max_mb: int = 750) -> None:
        self.cache_dir = cache_dir.resolve()
        self.image_base_url = image_base_url.rstrip("/")
        self.max_bytes = max(20, max_mb) * 1024 * 1024
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._writes_since_check = 0
        self._client = httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        )

    async def close(self) -> None:
        await self._client.aclose()

    def _resolve_target(self, size: str, image_path: str) -> tuple[Path, str] | None:
        clean_size = size.strip()
        clean_name = image_path.lstrip("/").strip()
        if not _SAFE_SIZE_RE.match(clean_size) or not _SAFE_FILE_RE.match(clean_name):
            return None
        target = (self.cache_dir / clean_size / clean_name).resolve()
        if not str(target).startswith(str(self.cache_dir)):
            return None
        remote_url = f"{self.image_base_url}/{clean_size}/{clean_name}"
        return target, remote_url

    async def get_or_fetch(self, size: str, image_path: str) -> Path | None:
        resolved = self._resolve_target(size, image_path)
        if not resolved:
            return None
        target, remote_url = resolved
        if target.exists() and target.stat().st_size > 0:
            target.touch()
            return target

        try:
            resp = await self._client.get(remote_url)
            if resp.status_code != 200 or not resp.content:
                return None
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_bytes(resp.content)
            tmp.replace(target)
            self._writes_since_check += 1
            if self._writes_since_check >= 50:
                self._writes_since_check = 0
                self._enforce_budget()
            return target
        except Exception as exc:
            logger.debug("Artwork fetch failed for %s: %s", remote_url, exc)
            return None

    async def warm(self, size: str, image_path: str | None) -> None:
        if image_path:
            await self.get_or_fetch(size, image_path)

    def stats(self) -> dict[str, int | float]:
        total_bytes = 0
        file_count = 0
        for p in self.cache_dir.rglob("*"):
            if p.is_file() and not p.name.endswith(".tmp"):
                total_bytes += p.stat().st_size
                file_count += 1
        return {
            "files": file_count,
            "size_mb": round(total_bytes / (1024 * 1024), 2),
            "max_mb": round(self.max_bytes / (1024 * 1024), 1),
        }

    def _enforce_budget(self) -> None:
        files: list[tuple[float, int, Path]] = []
        total_bytes = 0
        for p in self.cache_dir.rglob("*"):
            if p.is_file() and not p.name.endswith(".tmp"):
                st = p.stat()
                total_bytes += st.st_size
                files.append((st.st_mtime, st.st_size, p))
        if total_bytes <= self.max_bytes:
            return
        files.sort(key=lambda item: item[0])
        for _, size, path in files:
            if total_bytes <= self.max_bytes * 0.85:
                break
            try:
                path.unlink(missing_ok=True)
                total_bytes -= size
            except OSError:
                pass
