"""N-node Active/Standby High Availability controller with LAN-witness failover."""

from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import os
import secrets
import shutil
import socket
import struct
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from .atv.adapter import AppleTVAdapter
from .config import Settings
from .security import is_allowed_host, parse_extra_hosts
from .state import HomeHubContainer

logger = logging.getLogger(__name__)


def local_lan_ips() -> list[str]:
    """Return primary non-loopback IPv4 address(es) on the local LAN."""
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    return ips


def detect_default_gateway_ipv4() -> str:
    """Read the Linux default IPv4 gateway address from /proc/net/route."""
    route_path = Path("/proc/net/route")
    if not route_path.is_file():
        return ""
    try:
        lines = route_path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return ""
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 4:
            continue
        dest_hex, gw_hex, flags_hex = parts[1], parts[2], parts[3]
        try:
            flags = int(flags_hex, 16)
            if dest_hex == "00000000" and (flags & 0x2):
                gw_int = int(gw_hex, 16)
                return socket.inet_ntoa(struct.pack("<L", gw_int))
        except (ValueError, OSError):
            continue
    return ""


async def _probe_host_reachable(host: str, timeout_sec: float = 1.2) -> bool:
    """Verify LAN witness host responds to ICMP ping or TCP connect on common router ports."""
    if not host:
        return False
    # Fast TCP probe on 80/443/53 first (avoids spawning ping when router answers TCP or RST quickly)
    for port in (80, 443, 53):
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout_sec / 2)
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
            return True
        except ConnectionRefusedError:
            # TCP RST proves the host is live and reachable on the LAN!
            return True
        except (OSError, asyncio.TimeoutError):
            continue

    ping_bin = shutil.which("ping")
    if ping_bin:
        try:
            proc = await asyncio.create_subprocess_exec(
                ping_bin,
                "-c",
                "1",
                "-W",
                str(max(1, int(timeout_sec))),
                host,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=timeout_sec + 1.0)
            return proc.returncode == 0
        except (OSError, asyncio.TimeoutError):
            return False
    return False


def sanitize_redirect_path(path: str, query: str = "") -> str:
    """Ensure a relative path cannot become a protocol-relative or open redirect."""
    clean_path = "/" + (path or "").lstrip("/")
    if query:
        return f"{clean_path}?{query}"
    return clean_path


def is_safe_lan_redirect_base(url: str, extra_hosts: set[str] | None = None) -> bool:
    """Permit redirects strictly to verified HTTP(S) LAN/local origins."""
    if not url:
        return False
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    return is_allowed_host(parsed.hostname, extra_hosts)


class ClusterController:
    """Manages active/standby lifecycle, peer health monitoring, LAN-witness failover, and DB sync hooks."""

    def __init__(
        self,
        settings: Settings,
        adapter: AppleTVAdapter | None = None,
        witness_probe: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings
        self._adapter = adapter
        self._witness_probe = witness_probe
        self.extra_hosts = parse_extra_hosts(settings.extra_trusted_hosts)
        self.hostname = socket.gethostname()
        self.instance_id = secrets.token_hex(8)

        self.role: str = "starting"  # starting | active | standby | draining
        self.manual_standby: bool = False
        self.hub: HomeHubContainer | None = None

        self.active_since: float = 0.0
        self.last_transition_mono: float = 0.0
        self.missed_heartbeats: int = 0
        self.witness_missed_checks: int = 0
        self.lan_witness_ok: bool = True
        self.lan_witness_target: str = ""
        self._witness_was_down: bool = False
        self._non_default_wait_until: float = 0.0
        self._rank_wait_until: float = 0.0
        self._handoff_hold_until: float = 0.0
        self.handoff_target_url: str = ""

        self.peer_states: dict[str, dict[str, Any]] = {}
        self.peer_reachable: bool = False
        self.peer_health: dict[str, Any] = {}
        self.peer_last_checked_mono: float = 0.0
        self.last_failover_reason: str = ""

        self._transition_lock = asyncio.Lock()
        self._monitor_task: asyncio.Task[None] | None = None
        self._debounced_push_task: asyncio.Task[None] | None = None
        self._mdns_proc: asyncio.subprocess.Process | None = None
        self._client: httpx.AsyncClient | None = None
        self._stop_event = asyncio.Event()

    def _is_obviously_self_url(self, url: str) -> bool:
        """Return True if a configured URL statically resolves to this running host+port."""
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if port != self.settings.port:
            return False
        local_names = {
            self.hostname.lower(),
            f"{self.hostname.lower()}.local",
            socket.getfqdn().lower(),
            "localhost",
            "127.0.0.1",
            "::1",
            *(ip.lower() for ip in local_lan_ips()),
        }
        return host in local_names

    @property
    def peer_urls(self) -> list[str]:
        return [
            u
            for u in self.settings.effective_peer_urls
            if not self._is_obviously_self_url(u)
            and self.peer_states.get(u, {}).get("instance_id") != self.instance_id
        ]

    @property
    def peer_url(self) -> str:
        active = self._best_active_peer()
        if active:
            return str(active.get("url") or "")
        if self.peer_health and self.peer_health.get("_source_url"):
            return str(self.peer_health["_source_url"])
        peers = self.peer_urls
        return peers[0] if peers else ""

    @property
    def node_priority(self) -> int:
        return self.settings.effective_node_priority

    @property
    def cluster_enabled(self) -> bool:
        return bool(self.peer_urls) and bool(self.settings.failover_enabled)

    def compute_lan_urls(self) -> list[str]:
        """Return active LAN URLs for connecting from household devices."""
        if self.settings.public_url.strip():
            return [self.settings.public_url.strip().rstrip("/")]
        port = self.settings.port
        urls: list[str] = []
        alias = self.settings.mdns_alias.strip()
        if alias and self._mdns_proc is not None and self._mdns_proc.returncode is None:
            urls.append(f"http://{alias}:{port}")
        for ip in local_lan_ips():
            urls.append(f"http://{ip}:{port}")
        urls.append(f"http://{self.hostname}.local:{port}")
        # Preserve order without duplicates
        return list(dict.fromkeys(urls))

    def primary_url(self) -> str:
        """Return best LAN URL for clients (IPv4 LAN IP preferred for universal phone compatibility)."""
        if self.settings.public_url.strip():
            return self.settings.public_url.strip().rstrip("/")
        ips = local_lan_ips()
        if ips:
            return f"http://{ips[0]}:{self.settings.port}"
        return f"http://{self.hostname}.local:{self.settings.port}"

    def _write_role_file(self, role: str, *, include_pid: bool = True) -> None:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "role": role,
            "active": role == "active",
            "pid": os.getpid() if include_pid else 0,
            "hostname": self.hostname,
            "is_default": bool(self.settings.is_default_host),
            "port": self.settings.port,
            "primary_url": self.primary_url(),
            "active_since": self.active_since if role == "active" else 0.0,
            "updated_at": time.time(),
        }
        tmp = self.settings.role_state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.settings.role_state_path)

    async def _start_mdns_alias(self) -> None:
        alias = self.settings.mdns_alias.strip()
        if not alias or self.settings.mock_mode:
            return
        avahi_bin = shutil.which("avahi-publish")
        ips = local_lan_ips()
        if not avahi_bin or not ips:
            return
        await self._stop_mdns_alias()
        try:
            self._mdns_proc = await asyncio.create_subprocess_exec(
                avahi_bin,
                "-a",
                "-R",
                alias,
                ips[0],
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            logger.info("Published floating mDNS alias %s -> %s", alias, ips[0])
        except OSError as exc:
            logger.warning("Failed starting avahi-publish for %s: %s", alias, exc)
            self._mdns_proc = None

    async def _stop_mdns_alias(self) -> None:
        proc = self._mdns_proc
        self._mdns_proc = None
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except (ProcessLookupError, asyncio.TimeoutError):
            try:
                proc.kill()
            except ProcessLookupError:
                pass

    async def _run_sync_script(self, *args: str, timeout_sec: float = 15.0) -> bool:
        if self.settings.mock_mode or not self.settings.effective_sync_peers:
            return True
        script = Path(__file__).resolve().parents[2] / "deploy" / "sync_db.py"
        if not script.is_file():
            return False
        python_bin = shutil.which("python3") or "/usr/bin/python3"
        try:
            proc = await asyncio.create_subprocess_exec(
                python_bin,
                str(script),
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
            if proc.returncode != 0:
                logger.warning("sync_db.py %s returned %s: %s", " ".join(args), proc.returncode, stderr.decode("utf-8", errors="ignore").strip())
                return False
            return True
        except (OSError, asyncio.TimeoutError) as exc:
            logger.warning("sync_db.py %s failed: %s", " ".join(args), exc)
            return False

    def schedule_db_push(self, delay_sec: float = 5.0) -> None:
        """Schedule a debounced background DB snapshot push after high-value writes."""
        if self.settings.mock_mode or not self.settings.effective_sync_peers or self.role != "active":
            return
        if self._debounced_push_task and not self._debounced_push_task.done():
            self._debounced_push_task.cancel()

        async def _runner() -> None:
            try:
                await asyncio.sleep(delay_sec)
                if self.role == "active" and not self._stop_event.is_set():
                    await self._run_sync_script("push", "--quiet", timeout_sec=30.0)
            except asyncio.CancelledError:
                return

        self._debounced_push_task = asyncio.create_task(_runner())

    async def check_lan_witness(self) -> bool:
        """Verify this node still has home LAN reachability (prevents false failover on router/Wi-Fi drop)."""
        if not self.settings.lan_witness_enabled:
            self.lan_witness_ok = True
            self.lan_witness_target = "disabled"
            return True

        if self._witness_probe is not None:
            res = self._witness_probe()
            if asyncio.iscoroutine(res):
                res = await res
            self.lan_witness_ok = bool(res)
            self.lan_witness_target = "custom-probe"
            return self.lan_witness_ok

        target = self.settings.lan_witness_host.strip()
        if not target:
            if self.settings.mock_mode:
                self.lan_witness_ok = True
                self.lan_witness_target = "mock-lan"
                return True
            if not local_lan_ips():
                self.lan_witness_ok = False
                self.lan_witness_target = "no-lan-ip"
                return False
            target = detect_default_gateway_ipv4()
            if not target:
                self.lan_witness_ok = False
                self.lan_witness_target = "no-gateway"
                return False

        self.lan_witness_target = target
        ok = await _probe_host_reachable(target, timeout_sec=min(1.5, self.settings.failover_probe_timeout_sec))
        self.lan_witness_ok = ok
        return ok

    def _node_rank_key(self, priority: int, hostname: str, url: str) -> tuple[int, str, str]:
        return (int(priority), str(hostname or ""), str(url or "").rstrip("/"))

    def _peer_sort_key(self, peer_data: dict[str, Any]) -> tuple[int, str, str]:
        prio = peer_data.get("node_priority")
        if prio is None:
            prio = 10 if peer_data.get("is_default") else 100
        return self._node_rank_key(
            int(prio),
            str(peer_data.get("hostname") or ""),
            str(peer_data.get("primary_url") or peer_data.get("_source_url") or ""),
        )

    def _active_peers(self) -> list[dict[str, Any]]:
        actives = [
            st
            for st in self.peer_states.values()
            if st.get("reachable") and st.get("role") == "active"
        ]
        actives.sort(key=self._peer_sort_key)
        return actives

    def _best_active_peer(self) -> dict[str, Any] | None:
        actives = self._active_peers()
        return actives[0] if actives else None

    def _standby_peers(self) -> list[dict[str, Any]]:
        standbys = [
            st
            for st in self.peer_states.values()
            if st.get("reachable") and st.get("role") == "standby"
        ]
        standbys.sort(key=self._peer_sort_key)
        return standbys

    def best_handoff_peer(self, target_url: str | None = None) -> dict[str, Any] | None:
        standbys = self._standby_peers()
        if not standbys:
            return None
        if target_url:
            clean = target_url.strip().rstrip("/")
            for st in standbys:
                if clean in {str(st.get("url") or "").rstrip("/"), str(st.get("primary_url") or "").rstrip("/")}:
                    return st
            return None
        return standbys[0]

    async def _probe_single_peer(self, url: str) -> dict[str, Any]:
        if self._client is None:
            return {"url": url, "reachable": False, "role": "", "hostname": "", "primary_url": url}
        try:
            res = await self._client.get(
                f"{url}/api/health",
                timeout=self.settings.failover_probe_timeout_sec,
            )
            if res.status_code == 200:
                data = res.json()
                if isinstance(data, dict) and data.get("app") == "AppleTV-HomeHub":
                    enriched = dict(data)
                    enriched["url"] = url
                    enriched["_source_url"] = url
                    enriched["reachable"] = True
                    return enriched
        except Exception:
            pass
        return {
            "url": url,
            "_source_url": url,
            "reachable": False,
            "role": "",
            "hostname": "",
            "primary_url": url,
        }

    async def probe_peer(self, *, force: bool = False) -> dict[str, Any]:
        """Probe all configured peer servers concurrently and return summary of the best active/reachable peer."""
        peers = self.peer_urls
        if not peers or self._client is None:
            self.peer_states = {}
            self.peer_reachable = False
            self.peer_health = {}
            return {}

        now = time.monotonic()
        if not force and self.peer_states and (now - self.peer_last_checked_mono) < 1.5:
            return self.peer_health

        self.peer_last_checked_mono = now
        results = await asyncio.gather(*[self._probe_single_peer(u) for u in peers])

        next_states: dict[str, dict[str, Any]] = {}
        for item in results:
            if item.get("instance_id") == self.instance_id:
                continue
            next_states[str(item["url"])] = item
        self.peer_states = next_states

        reachable_list = [st for st in next_states.values() if st.get("reachable")]
        self.peer_reachable = bool(reachable_list)

        best = self._best_active_peer()
        if best is None and reachable_list:
            reachable_list.sort(key=self._peer_sort_key)
            best = reachable_list[0]
        self.peer_health = best or {}
        return self.peer_health

    def peer_primary_url(self) -> str:
        """Return verified LAN base URL of the highest-priority active peer, if any."""
        best = self._best_active_peer()
        if not best:
            return ""
        src_url = str(best.get("url") or best.get("_source_url") or "")
        candidate = str(best.get("primary_url") or src_url).strip().rstrip("/")
        if is_safe_lan_redirect_base(candidate, self.extra_hosts):
            return candidate
        if is_safe_lan_redirect_base(src_url, self.extra_hosts):
            return src_url
        return ""

    async def resolve_peer_redirect_url(self, path: str, query: str = "") -> str:
        """Resolve a safe redirect target on the active peer, or empty string if no peer is active."""
        await self.probe_peer(force=False)
        base = self.peer_primary_url()
        if not base:
            # One immediate forced refresh in case a peer just promoted
            await self.probe_peer(force=True)
            base = self.peer_primary_url()
        if not base:
            return ""
        return f"{base}{sanitize_redirect_path(path, query)}"

    def _wins_tie_against_peer(self, peer_data: dict[str, Any]) -> bool:
        """Deterministic split-brain tie-breaker: lower node_priority wins, then hostname, then primary_url."""
        local_key = self._node_rank_key(self.node_priority, self.hostname, self.primary_url())
        return local_key < self._peer_sort_key(peer_data)

    def _live_standby_rank(self) -> int:
        """Return 0-based failover rank among self + all currently reachable standbys."""
        candidates = [self._node_rank_key(self.node_priority, self.hostname, self.primary_url())]
        for st in self._standby_peers():
            candidates.append(self._peer_sort_key(st))
        candidates.sort()
        local_key = self._node_rank_key(self.node_priority, self.hostname, self.primary_url())
        return candidates.index(local_key) if local_key in candidates else 0

    async def execute_handoff(self, target_url: str) -> None:
        """Demote this node cleanly to standby and notify the selected standby peer to take over."""
        clean_target = target_url.strip().rstrip("/")
        hold_sec = max(6.0, float(self.settings.failover_poll_interval_sec) * 3.0)
        self.handoff_target_url = clean_target
        self._handoff_hold_until = time.monotonic() + hold_sec
        await self.demote_to_standby(reason="user_handoff", push_after=True, manual=False)
        self._handoff_hold_until = time.monotonic() + hold_sec
        if clean_target and self._client is not None:
            try:
                await self._client.post(
                    f"{clean_target}/api/cluster/accept-handoff",
                    timeout=max(5.0, float(self.settings.failover_probe_timeout_sec) * 3.0),
                )
            except Exception as exc:
                logger.warning("Failed sending accept-handoff to %s: %s", clean_target, exc)

    def _is_targeted_draining_handoff(self, draining_peer: dict[str, Any]) -> bool:
        target = str(draining_peer.get("handoff_target_url") or "").strip().rstrip("/")
        if not target:
            return False
        local_urls = {self.primary_url().rstrip("/"), *(u.rstrip("/") for u in self.compute_lan_urls())}
        return target in local_urls

    async def promote_to_active(self, *, reason: str = "startup", pull_first: bool = True) -> bool:
        """Transition this server into active mode (DB + pyatv + sync worker + floating mDNS)."""
        async with self._transition_lock:
            if self.role == "active" and self.hub is not None:
                return True

            if pull_first:
                await self._run_sync_script("pull", "--quiet", timeout_sec=15.0)

            lock_path = self.settings.data_dir / ".sync.lock"
            self.settings.data_dir.mkdir(parents=True, exist_ok=True)
            lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX)
                hub = HomeHubContainer(self.settings, adapter=self._adapter)
                await hub.start()
                self.hub = hub
                self.active_since = time.time()
                self.role = "active"
                self.manual_standby = False
                self.missed_heartbeats = 0
                self.witness_missed_checks = 0
                self._rank_wait_until = 0.0
                self._handoff_hold_until = 0.0
                self.handoff_target_url = ""
                self.last_transition_mono = time.monotonic()
                self.last_failover_reason = reason
                self._write_role_file("active")
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)

            await self._start_mdns_alias()
            logger.info("AppleTV-HomeHub promoted to ACTIVE (%s)", reason)
            return True

    async def demote_to_standby(
        self,
        *,
        reason: str = "manual",
        push_after: bool = True,
        manual: bool = False,
        pull_after: bool = False,
    ) -> bool:
        """Transition this server cleanly to lightweight standby redirector mode."""
        async with self._transition_lock:
            if self.role == "standby" and self.hub is None:
                self.manual_standby = manual
                self.last_failover_reason = reason
                self._write_role_file("standby")
                return True

            self.role = "draining"
            self._write_role_file("draining")
            await self._stop_mdns_alias()

            if self._debounced_push_task and not self._debounced_push_task.done():
                self._debounced_push_task.cancel()

            hub = self.hub
            self.hub = None
            if hub is not None:
                await hub.ws_hub.close_all(code=1012, reason="Server transitioned to standby")
                await hub.stop()

            self.active_since = 0.0
            self.role = "standby"
            self.manual_standby = manual
            self.missed_heartbeats = 0
            self.witness_missed_checks = 0
            self._rank_wait_until = 0.0
            self.handoff_target_url = ""
            self.last_transition_mono = time.monotonic()
            self.last_failover_reason = reason
            self._write_role_file("standby")

            if push_after:
                await self._run_sync_script("push", "--quiet", timeout_sec=15.0)
            if pull_after:
                await self._run_sync_script("pull", "--quiet", timeout_sec=15.0)

            logger.info("AppleTV-HomeHub demoted to STANDBY (%s)", reason)
            return True

    async def start(self) -> None:
        """Initialize ClusterController during FastAPI lifespan startup."""
        self._stop_event.clear()
        self._client = httpx.AsyncClient(follow_redirects=False)
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)

        initial = (self.settings.cluster_initial_role or "auto").strip().lower()

        if not self.cluster_enabled or initial == "active":
            await self.promote_to_active(reason="single_node" if not self.cluster_enabled else "forced_active", pull_first=False)
        elif initial == "standby":
            self.role = "standby"
            self.manual_standby = True
            self.last_failover_reason = "manual_standby"
            self._write_role_file("standby")
            await self.probe_peer(force=True)
        else:
            # Auto election: probe all peers first; if any peer is already active, join calmly as standby
            await self.probe_peer(force=True)
            if self._best_active_peer() is not None:
                self.role = "standby"
                self.manual_standby = False
                self.last_failover_reason = "peer_already_active_on_boot"
                self._write_role_file("standby")
            elif self.settings.is_default_host or self.node_priority <= 10:
                witness_ok = await self.check_lan_witness()
                if witness_ok:
                    await self.promote_to_active(reason="default_host_startup", pull_first=True)
                else:
                    self.role = "standby"
                    self.last_failover_reason = "awaiting_lan_witness_on_boot"
                    self._witness_was_down = True
                    self._write_role_file("standby")
            else:
                # Non-default host waits failover_non_default_wait_sec (15s) listening for higher-priority hosts
                self.role = "standby"
                self.manual_standby = False
                self.last_failover_reason = "non_default_startup_wait"
                self._non_default_wait_until = time.monotonic() + max(0.0, self.settings.failover_non_default_wait_sec)
                self._write_role_file("standby")

        if self.cluster_enabled:
            self._monitor_task = asyncio.create_task(self._monitor_loop())

    async def stop(self) -> None:
        """Gracefully drain active server (pushing final DB snapshot) and close clients."""
        self._stop_event.set()
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
            self._monitor_task = None

        if self._debounced_push_task:
            self._debounced_push_task.cancel()
            try:
                await self._debounced_push_task
            except asyncio.CancelledError:
                pass
            self._debounced_push_task = None

        was_active = self.role == "active"
        if was_active:
            self.role = "draining"
            self._write_role_file("draining")

        await self._stop_mdns_alias()

        hub = self.hub
        self.hub = None
        if hub is not None:
            await hub.ws_hub.close_all(code=1012, reason="Server shutting down")
            await hub.stop()

        self._write_role_file("stopped", include_pid=False)
        if was_active:
            await self._run_sync_script("push", "--quiet", timeout_sec=12.0)

        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _monitor_loop(self) -> None:
        """Background heartbeat, LAN witness check, automatic failover, and split-brain healing."""
        interval = max(0.1, float(self.settings.failover_poll_interval_sec))
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                break
            except asyncio.TimeoutError:
                pass

            try:
                await self._monitor_tick()
            except Exception as exc:
                logger.warning("Cluster monitor tick error: %s", exc)

    async def _monitor_tick(self) -> None:
        await self.probe_peer(force=True)
        active_peers = self._active_peers()
        now = time.monotonic()

        if self.role == "active":
            # 1. N-node Split-brain healing: yield cleanly whenever a higher-priority peer is also active
            higher = [p for p in active_peers if not self._wins_tie_against_peer(p)]
            if higher:
                winner = higher[0]
                logger.warning(
                    "Split-brain detected with higher-priority host %s; demoting to standby.",
                    winner.get("hostname") or winner.get("url"),
                )
                await self.demote_to_standby(reason="split_brain_yield_to_priority", push_after=False, pull_after=True)
                return

            # 2. Active self-fencing: step down cleanly if our own LAN/gateway disappears
            witness_ok = await self.check_lan_witness()
            if witness_ok:
                self.witness_missed_checks = 0
            else:
                self.witness_missed_checks += 1
                if self.witness_missed_checks >= max(1, self.settings.failover_miss_threshold):
                    logger.warning("LAN witness failed %d times while active; self-fencing to standby.", self.witness_missed_checks)
                    self._witness_was_down = True
                    await self.demote_to_standby(reason="active_lan_loss_self_fence", push_after=False)
            return

        if self.role != "standby":
            return

        if self.manual_standby:
            return

        # Hold briefly after initiating an explicit user handoff so the chosen peer finishes promoting
        if self._handoff_hold_until > 0.0 and now < self._handoff_hold_until:
            if active_peers:
                self._handoff_hold_until = 0.0
            else:
                return
        else:
            self._handoff_hold_until = 0.0

        # Any peer is active -> reset failure counters and stay calm in standby
        if active_peers:
            self.missed_heartbeats = 0
            self._witness_was_down = False
            self._non_default_wait_until = 0.0
            self._rank_wait_until = 0.0
            return

        # Check LAN witness before ever considering promotion
        witness_ok = await self.check_lan_witness()
        if not witness_ok:
            self.missed_heartbeats = 0
            self._rank_wait_until = 0.0
            self._witness_was_down = True
            return

        # Router / LAN just recovered: non-default nodes wait before attempting takeover
        if self._witness_was_down:
            self._witness_was_down = False
            if not (self.settings.is_default_host or self.node_priority <= 10):
                self._non_default_wait_until = now + max(0.0, self.settings.failover_non_default_wait_sec)
                self.missed_heartbeats = 0
                return

        rank = self._live_standby_rank()

        # Respect non-default startup / router-recovery listening window (Rank 0 promotes first)
        if self._non_default_wait_until > 0.0:
            if now < self._non_default_wait_until:
                return
            rank_extra = rank * max(0.0, float(self.settings.failover_rank_delay_sec))
            if rank > 0 and now < (self._non_default_wait_until + rank_extra):
                return
            self._non_default_wait_until = 0.0
            self._rank_wait_until = 0.0
            await self.promote_to_active(reason="non_default_wait_elapsed_peer_absent", pull_first=True)
            return

        # Planned handoff: honor explicit target peer if named, otherwise Rank 0 promotes immediately
        draining_peers = [st for st in self.peer_states.values() if st.get("reachable") and st.get("role") == "draining"]
        for dpeer in draining_peers:
            has_explicit_target = bool(str(dpeer.get("handoff_target_url") or "").strip())
            if self._is_targeted_draining_handoff(dpeer) or (not has_explicit_target and rank == 0):
                await self.promote_to_active(reason="peer_graceful_draining", pull_first=True)
                return

        # Respect anti-flap cooldown
        cooldown = max(0.0, float(self.settings.failover_cooldown_sec))
        in_cooldown = self.last_transition_mono > 0.0 and (now - self.last_transition_mono) < cooldown
        if in_cooldown:
            return

        self.missed_heartbeats += 1
        if self.missed_heartbeats < max(1, self.settings.failover_miss_threshold):
            return

        # Stagger multi-standby failover by priority rank so higher-priority standby promotes cleanly first
        if rank == 0:
            self._rank_wait_until = 0.0
            await self.promote_to_active(reason="peer_heartbeat_timeout", pull_first=True)
            return

        rank_delay = rank * max(0.0, float(self.settings.failover_rank_delay_sec))
        if self._rank_wait_until <= 0.0:
            self._rank_wait_until = now + rank_delay
            return
        if now >= self._rank_wait_until:
            self._rank_wait_until = 0.0
            await self.promote_to_active(reason="peer_heartbeat_timeout", pull_first=True)

    def read_sync_meta(self) -> dict[str, Any]:
        meta_path = self.settings.data_dir / "sync_meta.json"
        if not meta_path.is_file():
            return {}
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    async def health_payload(self) -> dict[str, Any]:
        tmdb_configured = False
        if self.hub is not None:
            try:
                tmdb_configured = bool(await self.hub.sync_worker.get_tmdb_key())
            except Exception:
                tmdb_configured = False

        peer_urls: list[str] = []
        p_primary = self.peer_primary_url()
        if p_primary:
            peer_urls.append(p_primary)
        for u in self.peer_urls:
            st = self.peer_states.get(u, {})
            cand = str(st.get("primary_url") or u).strip().rstrip("/")
            if cand and cand not in peer_urls:
                peer_urls.append(cand)
            if u not in peer_urls:
                peer_urls.append(u)
        alias = self.settings.mdns_alias.strip()
        if alias and not self.settings.mock_mode:
            alias_url = f"http://{alias}:{self.settings.port}"
            if alias_url not in peer_urls:
                peer_urls.insert(0, alias_url)

        peers_summary = [
            {
                "url": str(st.get("url") or u),
                "reachable": bool(st.get("reachable")),
                "role": str(st.get("role") or ""),
                "hostname": str(st.get("hostname") or ""),
                "is_default": bool(st.get("is_default")),
                "node_priority": int(
                    st.get("node_priority")
                    if st.get("node_priority") is not None
                    else (10 if st.get("is_default") else 100)
                ),
                "primary_url": str(st.get("primary_url") or u),
            }
            for u in self.peer_urls
            for st in [self.peer_states.get(u, {"url": u, "reachable": False, "role": "", "hostname": "", "primary_url": u})]
        ]

        return {
            "ok": True,
            "app": "AppleTV-HomeHub",
            "instance_id": self.instance_id,
            "role": self.role,
            "active": self.role == "active",
            "manual_standby": self.manual_standby,
            "hostname": self.hostname,
            "port": self.settings.port,
            "is_default": bool(self.settings.is_default_host),
            "node_priority": self.node_priority,
            "node_count": 1 + len(self.peer_urls),
            "primary_url": self.primary_url(),
            "lan_urls": self.compute_lan_urls(),
            "cluster_enabled": self.cluster_enabled,
            "handoff_target_url": self.handoff_target_url,
            "peer_url": self.peer_url,
            "peer_reachable": self.peer_reachable,
            "peer_role": str(self.peer_health.get("role") or ""),
            "peer_hostname": str(self.peer_health.get("hostname") or ""),
            "peer_primary_url": p_primary,
            "peer_urls": peer_urls,
            "peers": peers_summary,
            "lan_witness_ok": self.lan_witness_ok,
            "lan_witness_target": self.lan_witness_target,
            "last_failover_reason": self.last_failover_reason,
            "mock_mode": self.settings.mock_mode,
            "tmdb_configured": tmdb_configured,
        }

    async def cluster_status_payload(self) -> dict[str, Any]:
        base = await self.health_payload()
        meta = self.read_sync_meta()
        base.update(
            {
                "last_sync_at": str(meta.get("last_sync_at") or ""),
                "writer_host": str(meta.get("writer_host") or ""),
                "writer_epoch_ms": int(meta.get("writer_epoch_ms") or 0),
                "mdns_alias": self.settings.mdns_alias,
                "mdns_alias_active": bool(self._mdns_proc is not None and self._mdns_proc.returncode is None),
                "failover_poll_interval_sec": self.settings.failover_poll_interval_sec,
                "failover_miss_threshold": self.settings.failover_miss_threshold,
                "failover_non_default_wait_sec": self.settings.failover_non_default_wait_sec,
                "failover_rank_delay_sec": self.settings.failover_rank_delay_sec,
                "can_handoff": bool(
                    self.role == "active"
                    and self.cluster_enabled
                    and self.best_handoff_peer() is not None
                ),
            }
        )
        return base
