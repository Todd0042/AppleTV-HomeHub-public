"""FastAPI application entrypoint for AppleTV-HomeHub with Active/Standby HA failover."""

from __future__ import annotations

from contextlib import asynccontextmanager
from html import escape
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

from .api import catalog, devices, providers, remote, settings as settings_api, ws
from .atv.adapter import AppleTVAdapter
from .cluster import ClusterController
from .config import Settings, get_settings
from .security import LanOnlySecurityMiddleware

_STANDBY_PASSTHROUGH_PATHS = {"/api/health", "/api/cluster/status"}


def _render_unavailable_html(cluster: ClusterController) -> str:
    host_label = escape(cluster.hostname)
    role_label = escape(cluster.role)
    peer_label = escape(", ".join(cluster.peer_urls) or "None (standalone mode)")
    reason_label = escape(cluster.last_failover_reason or "waiting for active server")
    return f"""<!doctype html>
<html lang="en" class="dark">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <meta http-equiv="refresh" content="5" />
  <title>AppleTV-HomeHub — Temporarily Unavailable</title>
  <style>
    body {{
      margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center;
      background: #090b10; color: #f4f4f6; font-family: system-ui, -apple-system, sans-serif;
      padding: 24px; box-sizing: border-box;
    }}
    .card {{
      max-width: 440px; width: 100%; border-radius: 24px; padding: 28px;
      background: linear-gradient(180deg, rgba(22,27,39,.92), rgba(14,18,27,.96));
      border: 1px solid rgba(255,255,255,.1); box-shadow: 0 20px 50px rgba(0,0,0,.5);
      text-align: center;
    }}
    h1 {{ margin: 0 0 10px; font-size: 20px; }}
    p {{ margin: 0 0 18px; font-size: 14px; line-height: 1.5; color: #a1a1aa; }}
    .meta {{
      font-size: 12px; color: #71717a; background: rgba(0,0,0,.35);
      border: 1px solid rgba(255,255,255,.06); border-radius: 14px;
      padding: 12px; text-align: left; margin-bottom: 18px;
    }}
    button {{
      border: 0; border-radius: 12px; padding: 10px 18px; font-size: 13px; font-weight: 700;
      background: #22d3ee; color: #090b10; cursor: pointer;
    }}
  </style>
</head>
<body>
  <div class="card">
    <h1>AppleTV-HomeHub Unavailable</h1>
    <p>Neither HomeHub server is currently active. This page automatically checks again every 5 seconds and will connect as soon as a server comes online.</p>
    <div class="meta">
      <div><strong>This host:</strong> {host_label} ({role_label})</div>
      <div><strong>Peer:</strong> {peer_label}</div>
      <div><strong>Status:</strong> {reason_label}</div>
    </div>
    <button type="button" onclick="window.location.reload()">Retry Now</button>
  </div>
</body>
</html>"""


class StandbyFailoverMiddleware(BaseHTTPMiddleware):
    """When this node is in standby/starting/draining, redirect to active peer or return 503."""

    async def dispatch(self, request: Request, call_next):
        if request.url.path in _STANDBY_PASSTHROUGH_PATHS:
            return await call_next(request)

        cluster: ClusterController | None = getattr(request.app.state, "cluster", None)
        if cluster is None or cluster.role == "active":
            return await call_next(request)

        redirect_target = await cluster.resolve_peer_redirect_url(
            request.url.path,
            request.url.query,
        )
        if redirect_target:
            status = 302 if request.method in {"GET", "HEAD"} else 307
            return RedirectResponse(
                url=redirect_target,
                status_code=status,
                headers={"Cache-Control": "no-store"},
            )

        if request.url.path.startswith("/api/"):
            return JSONResponse(
                status_code=503,
                content={
                    "detail": "AppleTV-HomeHub is currently unavailable — neither server is active.",
                    "role": cluster.role,
                    "node_count": 1 + len(cluster.peer_urls),
                    "peer_reachable": cluster.peer_reachable,
                    "peer_role": str(cluster.peer_health.get("role") or ""),
                },
                headers={"Cache-Control": "no-store", "Retry-After": "5"},
            )

        return HTMLResponse(
            content=_render_unavailable_html(cluster),
            status_code=503,
            headers={"Cache-Control": "no-store", "Retry-After": "5"},
        )


def create_app(
    settings: Settings | None = None,
    adapter: AppleTVAdapter | None = None,
    witness_probe: Callable[[], Any] | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        cluster = ClusterController(cfg, adapter=adapter, witness_probe=witness_probe)
        app.state.cluster = cluster
        await cluster.start()
        app.state.hub = cluster.hub
        try:
            yield
        finally:
            await cluster.stop()
            app.state.hub = None

    app = FastAPI(
        title="AppleTV-HomeHub",
        version="0.2.0",
        description="LAN-only home hub for controlling household Apple TVs with Active/Standby HA failover.",
        lifespan=lifespan,
    )

    # Middleware runs LIFO in Starlette: LanOnlySecurityMiddleware wraps StandbyFailoverMiddleware.
    app.add_middleware(StandbyFailoverMiddleware)
    app.add_middleware(LanOnlySecurityMiddleware, extra_trusted_hosts=cfg.extra_trusted_hosts)

    app.include_router(devices.router)
    app.include_router(remote.router)
    app.include_router(providers.router)
    app.include_router(catalog.router)
    app.include_router(settings_api.router)
    app.include_router(ws.router)

    dist_dir: Path = cfg.frontend_dist_dir
    assets_dir = dist_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.api_route(
        "/api/{full_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        include_in_schema=False,
    )
    async def api_not_found(full_path: str):
        return JSONResponse(
            status_code=404,
            content={
                "detail": (
                    f"API endpoint '/api/{full_path}' not found — "
                    "restart the HomeHub service if the app was recently updated."
                )
            },
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path == "ws":
            return JSONResponse(status_code=404, content={"detail": "Not found"})
        if dist_dir.exists():
            candidate = (dist_dir / full_path).resolve()
            if full_path and candidate.is_file() and str(candidate).startswith(str(dist_dir.resolve())):
                return FileResponse(candidate)
            index_file = dist_dir / "index.html"
            if index_file.exists():
                return FileResponse(index_file)
        return JSONResponse(
            status_code=200,
            content={
                "app": "AppleTV-HomeHub",
                "message": "Backend API running. Build frontend (cd frontend && npm run build) to serve the Web UI.",
            },
        )

    return app


app = create_app()


def run() -> None:
    """CLI entrypoint to start uvicorn on configured LAN host and port."""
    import uvicorn

    cfg = get_settings()
    uvicorn.run("backend.app.main:app", host=cfg.host, port=cfg.port, reload=False)


if __name__ == "__main__":
    run()
