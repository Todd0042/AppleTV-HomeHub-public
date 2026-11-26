"""LAN-only network guardrails and DNS-rebinding protection."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

_LOCAL_HOSTNAMES = {"localhost", "localhost.localdomain", "testserver"}


def is_lan_ip(host_ip: str) -> bool:
    """Return True only when the IP address is loopback, RFC1918 private, or LAN link-local/ULA."""
    if not host_ip:
        return False
    clean_ip = host_ip.split("%", 1)[0].strip("[]")
    if clean_ip == "testclient":
        return True
    try:
        ip = ipaddress.ip_address(clean_ip)
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped

    return bool(ip.is_loopback or ip.is_private or ip.is_link_local)


def is_allowed_host(hostname: str, extra_hosts: set[str] | None = None) -> bool:
    """Validate Host/Origin hostname to block DNS-rebinding from public domains."""
    if not hostname:
        return False
    clean = hostname.strip().lower().rstrip(".")
    if clean in _LOCAL_HOSTNAMES or clean.endswith(".local"):
        return True
    if extra_hosts and clean in extra_hosts:
        return True
    machine_host = socket.gethostname().lower()
    if clean == machine_host or clean == f"{machine_host}.local":
        return True
    return is_lan_ip(clean)


def parse_host_header(header_value: str) -> str:
    """Extract hostname from an HTTP Host header (supporting IPv6 bracket notation)."""
    val = header_value.strip()
    if val.startswith("["):
        end = val.find("]")
        return val[1:end] if end != -1 else val
    return val.split(":", 1)[0]


def parse_extra_hosts(raw: str) -> set[str]:
    """Parse comma-separated hostnames into a normalized lowercase set."""
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


class LanOnlySecurityMiddleware(BaseHTTPMiddleware):
    """Reject non-LAN client IPs and DNS-rebinding Host/Origin headers."""

    def __init__(self, app, extra_trusted_hosts: str = "") -> None:
        super().__init__(app)
        self.extra_hosts = parse_extra_hosts(extra_trusted_hosts)

    async def dispatch(self, request: Request, call_next):
        client_host = request.client.host if request.client else ""
        if not is_lan_ip(client_host):
            return JSONResponse(
                status_code=403,
                content={"detail": "Access restricted strictly to local network (LAN) devices."},
            )

        host_header = request.headers.get("host", "")
        if host_header:
            hostname = parse_host_header(host_header)
            if not is_allowed_host(hostname, self.extra_hosts):
                return JSONResponse(
                    status_code=403,
                    content={"detail": f"Untrusted Host header '{hostname}' blocked (DNS-rebinding protection)."},
                )

        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and origin != "null":
                origin_host = urlparse(origin).hostname or ""
                if not is_allowed_host(origin_host, self.extra_hosts):
                    return JSONResponse(
                        status_code=403,
                        content={"detail": f"Cross-origin request from '{origin_host}' blocked."},
                    )

        # Permit read-only LAN-origin CORS strictly on /api/health for seamless open-tab failover discovery
        origin = request.headers.get("origin")
        is_health_cors = request.url.path == "/api/health" and request.method in {"GET", "OPTIONS"}
        allowed_cors_origin = ""
        if is_health_cors and origin and origin != "null":
            origin_host = urlparse(origin).hostname or ""
            if is_allowed_host(origin_host, self.extra_hosts):
                allowed_cors_origin = origin

        if request.method == "OPTIONS" and allowed_cors_origin:
            return JSONResponse(
                status_code=204,
                content=None,
                headers={
                    "Access-Control-Allow-Origin": allowed_cors_origin,
                    "Access-Control-Allow-Methods": "GET, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type",
                    "Vary": "Origin",
                },
            )

        response = await call_next(request)
        if allowed_cors_origin:
            response.headers["Access-Control-Allow-Origin"] = allowed_cors_origin
            response.headers["Vary"] = "Origin"
        return response
