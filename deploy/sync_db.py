#!/usr/bin/env python3
"""Safe atomic cross-machine synchronization of AppleTV-HomeHub SQLite DB, pairing storage, and artwork cache."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from typing import Any, Iterator

APP_DIR = Path(__file__).resolve().parent.parent
SERVICE_NAME = "appletv-homehub.service"
SYNC_TIMER_NAME = "appletv-homehub-dbsync.timer"
_SAFE_PEER_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._@-]*$")


def _read_kv_file(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def get_config_value(key: str, default: str = "") -> str:
    env_val = os.environ.get(key, "").strip()
    if env_val:
        return env_val
    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")).expanduser()
    for path in (APP_DIR / ".env", xdg_cfg / "appletv-homehub" / "sync.env"):
        vals = _read_kv_file(path)
        if vals.get(key, "").strip():
            return vals[key].strip()
    return default


def get_data_dir() -> Path:
    raw = get_config_value("HOMEHUB_DATA_DIR", "")
    path = Path(raw).expanduser() if raw else (Path.home() / ".local" / "share" / "appletv-homehub")
    return path


def _is_self_peer(peer: str) -> bool:
    host = peer.split("@", 1)[-1].strip().lower()
    local_names = {
        socket.gethostname().lower(),
        f"{socket.gethostname().lower()}.local",
        socket.getfqdn().lower(),
        "localhost",
        "127.0.0.1",
    }
    return host in local_names


def get_sync_peers() -> list[str]:
    """Return ordered list of unique, safe SSH sync peers excluding self."""
    raw = f"{get_config_value('HOMEHUB_SYNC_PEERS', '')},{get_config_value('HOMEHUB_SYNC_PEER', '')}"
    seen: set[str] = set()
    peers: list[str] = []
    for token in raw.replace("\n", ",").replace(" ", ",").split(","):
        peer = token.strip()
        if not peer or peer in seen:
            continue
        if not _SAFE_PEER_RE.match(peer):
            raise ValueError(f"Unsafe HOMEHUB_SYNC_PEER(S) value rejected: {peer!r}")
        if _is_self_peer(peer):
            continue
        seen.add(peer)
        peers.append(peer)
    return peers


def ensure_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)


@contextmanager
def file_lock(lock_path: Path) -> Iterator[None]:
    ensure_private_dir(lock_path.parent)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _has_active_server_proc() -> bool:
    proc = subprocess.run(["pgrep", "-f", r"backend\.app\.main"], capture_output=True, text=True, check=False)
    for line in proc.stdout.splitlines():
        pid_str = line.strip()
        if not pid_str.isdigit():
            continue
        try:
            cwd = Path(f"/proc/{pid_str}/cwd").resolve()
            if cwd == APP_DIR or (cwd / "backend" / "app" / "main.py").is_file():
                return True
        except OSError:
            continue
    return False


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_role_state(data_dir: Path) -> dict[str, Any]:
    """Read live Active/Standby role.json written by ClusterController."""
    role_path = data_dir / "role.json"
    if not role_path.is_file():
        return {}
    try:
        data = json.loads(role_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        pid = int(data.get("pid") or 0)
        if pid > 0 and _pid_is_alive(pid):
            return data
        return {"role": "stopped", "active": False, "pid": 0}
    except (OSError, ValueError):
        return {}


def is_local_service_active() -> bool:
    """Return True only when local AppleTV-HomeHub holds the ACTIVE DB/pyatv role."""
    role_state = read_role_state(get_data_dir())
    if role_state:
        return str(role_state.get("role") or "") == "active"
    res = subprocess.run(
        ["systemctl", "--user", "is-active", "--quiet", SERVICE_NAME],
        check=False,
    )
    if res.returncode == 0:
        return True
    return _has_active_server_proc()


def rotate_pre_sync_backup(data_dir: Path, db_path: Path, incoming_sha: str = "") -> None:
    """Keep up to 3 rotating safety backups before overwriting a modified local homehub.db."""
    if not db_path.is_file():
        return
    if incoming_sha and sha256_file(db_path) == incoming_sha:
        return
    try:
        for idx in (3, 2):
            src = data_dir / f"homehub.db.pre-sync.{idx - 1}.bak"
            dst = data_dir / f"homehub.db.pre-sync.{idx}.bak"
            if src.is_file():
                os.replace(src, dst)
        bak1 = data_dir / "homehub.db.pre-sync.1.bak"
        shutil.copy2(db_path, bak1)
        os.chmod(bak1, 0o600)
    except OSError:
        pass


def sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_sqlite_backup(src_db: Path, dest_db: Path) -> None:
    if dest_db.exists():
        dest_db.unlink()
    src_conn = sqlite3.connect(str(src_db), timeout=30.0)
    dst_conn = sqlite3.connect(str(dest_db))
    try:
        with dst_conn:
            src_conn.backup(dst_conn, pages=256)
        check = dst_conn.execute("PRAGMA integrity_check(1)").fetchone()
        if not check or str(check[0]).lower() != "ok":
            raise RuntimeError(f"SQLite backup integrity check failed: {check}")
    finally:
        dst_conn.close()
        src_conn.close()
    os.chmod(dest_db, 0o600)


def read_db_summary(db_path: Path) -> dict[str, int]:
    if not db_path.is_file():
        return {"media_items": 0, "devices": 0, "episodes": 0}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        return {
            "media_items": int(conn.execute("SELECT COUNT(*) FROM media_items").fetchone()[0]),
            "devices": int(conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]),
            "episodes": int(conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]),
        }
    except sqlite3.Error:
        return {"media_items": 0, "devices": 0, "episodes": 0}
    finally:
        conn.close()


def read_meta(data_dir: Path) -> dict[str, Any]:
    meta_path = data_dir / "sync_meta.json"
    if not meta_path.is_file():
        return {}
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def write_meta(data_dir: Path, meta: dict[str, Any]) -> None:
    meta_path = data_dir / "sync_meta.json"
    tmp = data_dir / "sync_meta.json.tmp"
    tmp.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, meta_path)


def _ssh_base(timeout_sec: int = 3) -> list[str]:
    return [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={timeout_sec}",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "ServerAliveInterval=4",
        "-o",
        "ServerAliveCountMax=2",
    ]


def run_remote_python(peer: str, script: str, args: list[str] | None = None, *, timeout_sec: int = 20) -> subprocess.CompletedProcess[str]:
    cmd = [*_ssh_base(), peer, "python3", "-", *(args or [])]
    return subprocess.run(cmd, input=script, text=True, capture_output=True, timeout=timeout_sec, check=False)


_REMOTE_PROBE_PY = r"""
import json, os, sqlite3, subprocess
from pathlib import Path

home = Path.home()
data_dir = Path(os.path.expanduser(os.environ.get("HOMEHUB_DATA_DIR") or str(home / ".local" / "share" / "appletv-homehub")))
role = "stopped"
active = False
role_path = data_dir / "role.json"
if role_path.is_file():
    try:
        rdata = json.loads(role_path.read_text(encoding="utf-8"))
        pid = int(rdata.get("pid") or 0)
        if pid > 0:
            os.kill(pid, 0)
            role = str(rdata.get("role") or "stopped")
            active = role == "active"
    except Exception:
        role = "stopped"
        active = False
else:
    svc_running = subprocess.run(["systemctl", "--user", "is-active", "--quiet", "appletv-homehub.service"]).returncode == 0
    if not svc_running:
        p = subprocess.run(["pgrep", "-f", r"backend\.app\.main"], capture_output=True, text=True)
        for pid_s in p.stdout.splitlines():
            if pid_s.strip().isdigit():
                try:
                    cwd = Path(f"/proc/{pid_s.strip()}/cwd").resolve()
                    if (cwd / "backend" / "app" / "main.py").is_file():
                        svc_running = True
                        break
                except OSError:
                    pass
    active = svc_running
    role = "active" if active else "stopped"

repo_dir = ""
unit_path = home / ".config" / "systemd" / "user" / "appletv-homehub.service"
if unit_path.is_file():
    for line in unit_path.read_text(errors="ignore").splitlines():
        if line.startswith("WorkingDirectory="):
            cand = Path(line.split("=", 1)[1].strip()).expanduser()
            if (cand / "stop.sh").is_file():
                repo_dir = str(cand)
                break
if not repo_dir:
    for cand in (home / "GitHub" / "AppleTV-HomeHub", home / "Documents" / "GitHub" / "AppleTV-HomeHub"):
        if (cand / "stop.sh").is_file():
            repo_dir = str(cand)
            break

meta = {}
meta_path = data_dir / "sync_meta.json"
if meta_path.is_file():
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        meta = {}

db_path = data_dir / "homehub.db"
wal_path = data_dir / "homehub.db-wal"
has_db = db_path.is_file()
mtime_ms = 0
counts = {"media_items": 0, "devices": 0, "episodes": 0}
if has_db:
    mtime_ms = max(
        int(db_path.stat().st_mtime * 1000),
        int(wal_path.stat().st_mtime * 1000) if wal_path.is_file() else 0,
    )
    try:
        c = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
        counts = {
            "media_items": int(c.execute("SELECT COUNT(*) FROM media_items").fetchone()[0]),
            "devices": int(c.execute("SELECT COUNT(*) FROM devices").fetchone()[0]),
            "episodes": int(c.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]),
        }
        c.close()
    except Exception:
        pass

print(json.dumps({
    "online": True,
    "host": os.uname().nodename,
    "active": active,
    "role": role,
    "repo_dir": repo_dir,
    "data_dir": str(data_dir),
    "has_db": has_db,
    "db_mtime_ms": mtime_ms,
    "meta": meta,
    "counts": counts,
}))
"""

_REMOTE_PREPARE_INCOMING_PY = r"""
from pathlib import Path
import fcntl, os

data_dir = Path(os.path.expanduser("~/.local/share/appletv-homehub"))
data_dir.mkdir(parents=True, exist_ok=True)
os.chmod(data_dir, 0o700)
stage = data_dir / ".sync-staging"
stage.mkdir(parents=True, exist_ok=True)
os.chmod(stage, 0o700)
print(json_dir := str(data_dir))
"""

_REMOTE_STAGE_PUSH_FINALIZE_PY = r"""
import fcntl, json, os, shutil, sqlite3, subprocess, sys
from pathlib import Path

home = Path.home()
data_dir = Path(os.path.expanduser(sys.argv[1]))
data_dir.mkdir(parents=True, exist_ok=True)
os.chmod(data_dir, 0o700)
lock_fd = os.open(data_dir / ".sync.lock", os.O_CREAT | os.O_RDWR, 0o600)
try:
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    active = False
    role_path = data_dir / "role.json"
    if role_path.is_file():
        try:
            rdata = json.loads(role_path.read_text(encoding="utf-8"))
            pid = int(rdata.get("pid") or 0)
            if pid > 0:
                os.kill(pid, 0)
                active = str(rdata.get("role") or "") == "active"
        except Exception:
            active = False
    else:
        active = subprocess.run(["systemctl", "--user", "is-active", "--quiet", "appletv-homehub.service"]).returncode == 0
        if not active:
            p = subprocess.run(["pgrep", "-f", r"backend\.app\.main"], capture_output=True, text=True)
            for pid_s in p.stdout.splitlines():
                if pid_s.strip().isdigit():
                    try:
                        cwd = Path(f"/proc/{pid_s.strip()}/cwd").resolve()
                        if (cwd / "backend" / "app" / "main.py").is_file():
                            active = True
                            break
                    except OSError:
                        pass
    if active:
        raise RuntimeError("Peer AppleTV-HomeHub became active; refusing DB overwrite.")

    stage = data_dir / ".sync-staging"
    inc_db = stage / "homehub.db"
    if not inc_db.is_file():
        raise FileNotFoundError(f"Missing staged DB {inc_db}")
    conn = sqlite3.connect(str(inc_db))
    try:
        chk = conn.execute("PRAGMA integrity_check(1)").fetchone()
        if not chk or str(chk[0]).lower() != "ok":
            raise RuntimeError(f"Staged DB failed integrity check: {chk}")
    finally:
        conn.close()

    cur_db = data_dir / "homehub.db"
    if cur_db.is_file():
        try:
            for idx in (3, 2):
                s = data_dir / f"homehub.db.pre-sync.{idx - 1}.bak"
                d = data_dir / f"homehub.db.pre-sync.{idx}.bak"
                if s.is_file():
                    os.replace(s, d)
            b1 = data_dir / "homehub.db.pre-sync.1.bak"
            shutil.copy2(cur_db, b1)
            os.chmod(b1, 0o600)
        except OSError:
            pass

    for suffix in ("homehub.db-wal", "homehub.db-shm"):
        (data_dir / suffix).unlink(missing_ok=True)
    os.chmod(inc_db, 0o600)
    os.replace(inc_db, cur_db)

    inc_pair = stage / "pyatv_storage.conf"
    if inc_pair.is_file():
        os.chmod(inc_pair, 0o600)
        os.replace(inc_pair, data_dir / "pyatv_storage.conf")

    inc_meta = stage / "sync_meta.json"
    if inc_meta.is_file():
        os.chmod(inc_meta, 0o600)
        os.replace(inc_meta, data_dir / "sync_meta.json")
    print("OK")
finally:
    fcntl.flock(lock_fd, fcntl.LOCK_UN)
    os.close(lock_fd)
"""

_REMOTE_PREPARE_PULL_SNAPSHOT_PY = r"""
import fcntl, hashlib, json, os, sqlite3, sys
from pathlib import Path

data_dir = Path(os.path.expanduser(sys.argv[1]))
if not (data_dir / "homehub.db").is_file():
    print(json.dumps({"has_db": False}))
    sys.exit(0)

lock_fd = os.open(data_dir / ".sync.lock", os.O_CREAT | os.O_RDWR, 0o600)
try:
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    stage = data_dir / ".sync-staging"
    stage.mkdir(parents=True, exist_ok=True)
    os.chmod(stage, 0o700)
    snap = stage / "pull_snapshot.db"
    if snap.exists():
        snap.unlink()
    src = sqlite3.connect(str(data_dir / "homehub.db"), timeout=30.0)
    dst = sqlite3.connect(str(snap))
    try:
        with dst:
            src.backup(dst, pages=256)
        chk = dst.execute("PRAGMA integrity_check(1)").fetchone()
        if not chk or str(chk[0]).lower() != "ok":
            raise RuntimeError(f"Snapshot integrity check failed: {chk}")
    finally:
        dst.close()
        src.close()
    os.chmod(snap, 0o600)
    h = hashlib.sha256()
    with snap.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    meta_path = data_dir / "sync_meta.json"
    meta = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    db_sha = h.hexdigest()
    pair_path = data_dir / "pyatv_storage.conf"
    pair_sha = ""
    if pair_path.is_file():
        ph = hashlib.sha256()
        ph.update(pair_path.read_bytes())
        pair_sha = ph.hexdigest()

    import subprocess, time
    is_active = False
    role_path = data_dir / "role.json"
    if role_path.is_file():
        try:
            rd = json.loads(role_path.read_text(encoding="utf-8"))
            pid = int(rd.get("pid") or 0)
            if pid > 0:
                os.kill(pid, 0)
                is_active = str(rd.get("role") or "") == "active"
        except Exception:
            is_active = False
    else:
        is_active = subprocess.run(["systemctl", "--user", "is-active", "--quiet", "appletv-homehub.service"]).returncode == 0

    if not meta or (is_active and (meta.get("db_sha256") != db_sha or meta.get("pairing_sha256") != pair_sha)):
        fallback_epoch = int((data_dir / "homehub.db").stat().st_mtime * 1000)
        meta = {
            "writer_host": meta.get("writer_host") or os.uname().nodename,
            "writer_epoch_ms": (
                max(int(time.time() * 1000), int(meta.get("writer_epoch_ms") or 0) + 1)
                if is_active
                else int(meta.get("writer_epoch_ms") or fallback_epoch)
            ),
            "db_sha256": db_sha if is_active else meta.get("db_sha256", db_sha),
            "pairing_sha256": pair_sha if is_active else meta.get("pairing_sha256", pair_sha),
            "last_sync_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        if is_active:
            tmp = data_dir / "sync_meta.json.tmp"
            tmp.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, meta_path)
    print(json.dumps({"has_db": True, "meta": meta}))
finally:
    fcntl.flock(lock_fd, fcntl.LOCK_UN)
    os.close(lock_fd)
"""


def probe_peer(peer: str) -> dict[str, Any] | None:
    if not peer:
        return None
    try:
        res = run_remote_python(peer, _REMOTE_PROBE_PY, timeout_sec=8)
    except subprocess.TimeoutExpired:
        return None
    if res.returncode != 0 or not res.stdout.strip():
        return None
    try:
        data = json.loads(res.stdout.strip().splitlines()[-1])
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def rsync_cmd(
    src: str,
    dest: str,
    *,
    chmod: str = "F600",
    compress: bool = True,
    extra: list[str] | None = None,
) -> None:
    ssh_str = " ".join(_ssh_base())
    flags = "-az" if compress else "-a"
    cmd = ["rsync", flags, f"--chmod={chmod}", "-e", ssh_str, *(extra or []), src, dest]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"rsync failed ({src} -> {dest}): {res.stderr.strip() or res.stdout.strip()}")


def push_to_peers(peers: list[str], *, force: bool = False, quiet: bool = False) -> int:
    """Push one consistent DB/pairing/artwork snapshot cleanly to all reachable standby peers."""
    if not peers:
        return 0
    data_dir = get_data_dir()
    db_path = data_dir / "homehub.db"
    if not db_path.is_file():
        if not quiet:
            print(f"No local database at {db_path}; skipping push.")
        return 0

    with file_lock(data_dir / ".sync.lock"):
        stage = data_dir / ".sync-staging"
        ensure_private_dir(stage)
        staged_db = stage / "homehub.db"
        atomic_sqlite_backup(db_path, staged_db)

        db_sha = sha256_file(staged_db)
        pair_path = data_dir / "pyatv_storage.conf"
        pair_sha = sha256_file(pair_path) if pair_path.is_file() else ""
        meta = read_meta(data_dir)
        changed = (
            meta.get("db_sha256") != db_sha
            or meta.get("pairing_sha256", "") != pair_sha
        )
        if changed or not meta.get("writer_epoch_ms"):
            meta = {
                "writer_host": socket.gethostname(),
                "writer_epoch_ms": max(int(time.time() * 1000), int(meta.get("writer_epoch_ms") or 0) + 1),
                "db_sha256": db_sha,
                "pairing_sha256": pair_sha,
                "last_sync_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            write_meta(data_dir, meta)

        exit_code = 0
        counts = read_db_summary(db_path)
        local_art = data_dir / "artwork_cache"

        for peer in peers:
            remote = probe_peer(peer)
            if not remote:
                if not quiet:
                    print(f"Sync peer {peer} is offline/unreachable; skipping.")
                continue
            if remote.get("active"):
                print(f"Refusing DB push to {peer}: AppleTV-HomeHub is currently ACTIVE there!", file=sys.stderr)
                exit_code = 1
                continue

            remote_meta = remote.get("meta") or {}
            remote_data_dir = remote["data_dir"]
            same_as_remote = (
                not force
                and remote.get("has_db")
                and remote_meta.get("db_sha256") == db_sha
                and remote_meta.get("pairing_sha256", "") == pair_sha
            )
            prep = run_remote_python(
                peer,
                "import os, sys; from pathlib import Path; d=Path(os.path.expanduser(sys.argv[1])); "
                "d.mkdir(parents=True, exist_ok=True); os.chmod(d, 0o700); "
                "(d/'.sync-staging').mkdir(parents=True, exist_ok=True); os.chmod(d/'.sync-staging', 0o700); "
                "(d/'artwork_cache').mkdir(parents=True, exist_ok=True)",
                [remote_data_dir],
            )
            if prep.returncode != 0:
                print(f"Failed preparing remote sync directory on {peer}: {prep.stderr}", file=sys.stderr)
                exit_code = 1
                continue

            if same_as_remote:
                if not quiet:
                    print(f"DB and pairing tokens already match peer {peer} ({db_sha[:12]}).")
                continue

            try:
                if local_art.is_dir():
                    rsync_cmd(
                        f"{local_art}/",
                        f"{peer}:{remote_data_dir}/artwork_cache/",
                        chmod="D755,F644",
                        compress=False,
                        extra=["--ignore-existing"],
                    )
                rsync_cmd(str(staged_db), f"{peer}:{remote_data_dir}/.sync-staging/homehub.db")
                if pair_path.is_file():
                    rsync_cmd(str(pair_path), f"{peer}:{remote_data_dir}/.sync-staging/pyatv_storage.conf")
                rsync_cmd(str(data_dir / "sync_meta.json"), f"{peer}:{remote_data_dir}/.sync-staging/sync_meta.json")
                fin = run_remote_python(peer, _REMOTE_STAGE_PUSH_FINALIZE_PY, [remote_data_dir], timeout_sec=30)
                if fin.returncode != 0:
                    raise RuntimeError(fin.stderr.strip() or fin.stdout.strip())
                if not quiet:
                    print(f"Synced DB snapshot to {peer}: {counts['media_items']} media items, {counts['devices']} devices.")
            except Exception as exc:
                print(f"Sync push failed for peer {peer}: {exc}", file=sys.stderr)
                exit_code = 1

        staged_db.unlink(missing_ok=True)
        return exit_code


def _pick_freshest_peer(peers: list[str], *, allow_active_peer: bool = False) -> tuple[str | None, dict[str, Any] | None]:
    candidates: list[tuple[int, int, str, dict[str, Any]]] = []
    for peer in peers:
        remote = probe_peer(peer)
        if not remote or not remote.get("has_db"):
            continue
        is_act = 1 if remote.get("active") else 0
        if is_act and not allow_active_peer:
            continue
        epoch = int((remote.get("meta") or {}).get("writer_epoch_ms") or 0)
        candidates.append((is_act, epoch, peer, remote))
    if not candidates:
        return None, None
    candidates.sort(key=lambda item: (item[1], item[0]), reverse=True)
    _, _, best_peer, best_remote = candidates[0]
    return best_peer, best_remote


def pull_from_peer(
    peer: str,
    *,
    force: bool = False,
    allow_active_peer: bool = False,
    quiet: bool = False,
) -> int:
    if is_local_service_active():
        print("Refusing DB pull: AppleTV-HomeHub is currently running locally!", file=sys.stderr)
        return 1

    remote = probe_peer(peer)
    if not remote:
        if not quiet:
            print(f"Sync peer {peer} is offline/unreachable; using local database.")
        return 0
    if not remote.get("has_db"):
        if not quiet:
            print(f"Peer {peer} has no database yet; keeping local state.")
        return 0
    if remote.get("active") and not allow_active_peer:
        print(f"Peer {peer} currently has AppleTV-HomeHub running; refusing unsafe pull.", file=sys.stderr)
        return 1

    data_dir = get_data_dir()
    with file_lock(data_dir / ".sync.lock"):
        if is_local_service_active():
            print("Refusing DB pull: local AppleTV-HomeHub became active!", file=sys.stderr)
            return 1

        ensure_private_dir(data_dir)
        remote_data_dir = remote["data_dir"]
        snap_res = run_remote_python(peer, _REMOTE_PREPARE_PULL_SNAPSHOT_PY, [remote_data_dir], timeout_sec=45)
        if snap_res.returncode != 0 or not snap_res.stdout.strip():
            raise RuntimeError(f"Remote snapshot failed on {peer}: {snap_res.stderr.strip()}")
        snap_info = json.loads(snap_res.stdout.strip().splitlines()[-1])
        if not snap_info.get("has_db"):
            return 0
        remote_meta = snap_info.get("meta") or {}

        local_db = data_dir / "homehub.db"
        local_meta = read_meta(data_dir)
        if not force and local_db.is_file():
            local_sha = sha256_file(local_db)
            local_epoch = int(local_meta.get("writer_epoch_ms") or 0)
            remote_epoch = int(remote_meta.get("writer_epoch_ms") or 0)
            if remote_meta.get("db_sha256") == local_sha and remote_meta.get("pairing_sha256", "") == sha256_file(data_dir / "pyatv_storage.conf"):
                return 0
            if local_epoch >= remote_epoch:
                if not quiet:
                    print(f"Local DB epoch ({local_epoch}) is current vs peer ({remote_epoch}); skipping pull.")
                return 0

        stage = data_dir / ".sync-staging"
        ensure_private_dir(stage)
        local_art = data_dir / "artwork_cache"
        local_art.mkdir(parents=True, exist_ok=True)
        rsync_cmd(
            f"{peer}:{remote_data_dir}/artwork_cache/",
            f"{local_art}/",
            chmod="D755,F644",
            compress=False,
            extra=["--ignore-existing"],
        )

        inc_db = stage / "pull_incoming.db"
        rsync_cmd(f"{peer}:{remote_data_dir}/.sync-staging/pull_snapshot.db", str(inc_db))
        conn = sqlite3.connect(str(inc_db))
        try:
            chk = conn.execute("PRAGMA integrity_check(1)").fetchone()
            if not chk or str(chk[0]).lower() != "ok":
                raise RuntimeError(f"Downloaded DB failed integrity check: {chk}")
        finally:
            conn.close()

        rotate_pre_sync_backup(data_dir, local_db, incoming_sha=sha256_file(inc_db))
        for suffix in ("homehub.db-wal", "homehub.db-shm"):
            (data_dir / suffix).unlink(missing_ok=True)
        os.chmod(inc_db, 0o600)
        os.replace(inc_db, local_db)

        inc_pair = stage / "pyatv_storage.conf"
        try:
            rsync_cmd(f"{peer}:{remote_data_dir}/pyatv_storage.conf", str(inc_pair))
            os.chmod(inc_pair, 0o600)
            os.replace(inc_pair, data_dir / "pyatv_storage.conf")
        except RuntimeError:
            pass

        if remote_meta:
            write_meta(data_dir, remote_meta)

        if not quiet:
            counts = read_db_summary(local_db)
            print(f"Pulled DB snapshot from {peer}: {counts['media_items']} media items, {counts['devices']} devices.")
        return 0


def pull_from_peers(
    peers: list[str],
    *,
    force: bool = False,
    allow_active_peer: bool = False,
    quiet: bool = False,
) -> int:
    if not peers:
        return 0
    best_peer, _ = _pick_freshest_peer(peers, allow_active_peer=allow_active_peer)
    if best_peer:
        return pull_from_peer(best_peer, force=force, allow_active_peer=allow_active_peer, quiet=quiet)
    # Check if every online peer was blocked only because it is currently active
    for peer in peers:
        remote = probe_peer(peer)
        if remote and remote.get("has_db") and remote.get("active") and not allow_active_peer:
            print(f"Peer {peer} currently has AppleTV-HomeHub running; refusing unsafe pull.", file=sys.stderr)
            return 1
    if not quiet:
        print("All configured sync peers are offline or empty; using local database.")
    return 0


def preflight_start(peers: list[str], *, takeover: bool = False) -> int:
    if not peers:
        return 0
    probed = [(p, probe_peer(p)) for p in peers]
    online = [(p, r) for p, r in probed if r]
    if not online:
        print("All configured sync peers offline; starting with local database.")
        return 0

    active_peers = [(p, r) for p, r in online if r.get("active")]
    if active_peers and not takeover:
        active_p, active_r = active_peers[0]
        print(
            f"Peer {active_p} ({active_r.get('host', active_p)}) is already ACTIVE. "
            "Pulling latest DB snapshot and starting locally in HA standby/failover mode..."
        )
        return pull_from_peer(active_p, allow_active_peer=True, quiet=False)

    if active_peers and takeover:
        restarted: list[str] = []
        for p, r in active_peers:
            repo_dir = r.get("repo_dir")
            if not repo_dir:
                print(f"Error: Cannot hand off from peer {p}: AppleTV-HomeHub directory not found remotely.", file=sys.stderr)
                return 1
            print(f"Demoting active AppleTV-HomeHub on peer {p} for takeover...")
            stop_cmd = [*_ssh_base(timeout_sec=5), p, "bash", "-lc", f"{shlex_quote(repo_dir)}/stop.sh --no-push"]
            stop_res = subprocess.run(stop_cmd, text=True, capture_output=True, timeout=30, check=False)
            if stop_res.returncode != 0:
                print(stop_res.stderr or stop_res.stdout, file=sys.stderr)
                return 1
            restarted.append(p)
        rc = pull_from_peers(peers, allow_active_peer=False, quiet=False)
        if rc == 0:
            for p in restarted:
                start_peer_cmd = [*_ssh_base(timeout_sec=5), p, "systemctl", "--user", "start", SERVICE_NAME]
                subprocess.run(start_peer_cmd, text=True, capture_output=True, timeout=15, check=False)
        return rc

    return pull_from_peers(peers, allow_active_peer=False, quiet=False)


def shlex_quote(s: str) -> str:
    return "'" + s.replace("'", "'\"'\"'") + "'"


def print_status(peers: list[str]) -> int:
    data_dir = get_data_dir()
    local_role = str(read_role_state(data_dir).get("role") or ("active" if is_local_service_active() else "stopped"))
    local_db = data_dir / "homehub.db"
    local_meta = read_meta(data_dir)
    timer_active = subprocess.run(
        ["systemctl", "--user", "is-active", "--quiet", SYNC_TIMER_NAME],
        check=False,
    ).returncode == 0
    print(f"Local host:      {socket.gethostname()}")
    print(f"Local server:    {local_role.upper()}")
    print(f"DB sync timer:   {'active' if timer_active else 'inactive'}")
    print(f"Local data dir:  {data_dir}")
    if local_db.is_file():
        c = read_db_summary(local_db)
        print(f"Local DB:        {c['media_items']} media, {c['devices']} devices, {c['episodes']} episodes (epoch={local_meta.get('writer_epoch_ms', 0)})")
    else:
        print("Local DB:        none")

    if not peers:
        print("Sync peers:      not configured (set HOMEHUB_SYNC_PEERS or HOMEHUB_SYNC_PEER)")
        return 0
    for idx, peer in enumerate(peers, start=1):
        remote = probe_peer(peer)
        if not remote:
            print(f"Sync peer [{idx}]:   {peer} (offline / unreachable)")
            continue
        rc = remote.get("counts") or {}
        rm = remote.get("meta") or {}
        peer_role = str(remote.get("role") or ("active" if remote.get("active") else "stopped")).upper()
        print(f"Sync peer [{idx}]:   {peer} (online, host={remote.get('host')}, server={peer_role})")
        print(f"  Peer DB [{idx}]:   {rc.get('media_items', 0)} media, {rc.get('devices', 0)} devices, {rc.get('episodes', 0)} episodes (epoch={rm.get('writer_epoch_ms', 0)})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="AppleTV-HomeHub N-node cross-machine DB sync utility.")
    parser.add_argument(
        "action",
        choices=["status", "push", "pull", "auto", "preflight-start"],
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--takeover", action="store_true")
    args = parser.parse_args()

    peers = get_sync_peers()
    if args.action == "status":
        return print_status(peers)
    if not peers:
        return 0

    if args.action == "push":
        return push_to_peers(peers, force=args.force, quiet=args.quiet)
    if args.action == "pull":
        return pull_from_peers(peers, force=args.force, allow_active_peer=args.force, quiet=args.quiet)
    if args.action == "preflight-start":
        return preflight_start(peers, takeover=args.takeover)
    if args.action == "auto":
        if is_local_service_active():
            return push_to_peers(peers, quiet=args.quiet)
        best_peer, remote = _pick_freshest_peer(peers, allow_active_peer=True)
        if not best_peer or not remote or not remote.get("has_db"):
            return 0
        local_db = get_data_dir() / "homehub.db"
        local_meta = read_meta(get_data_dir())
        remote_meta = remote.get("meta") or {}
        should_pull = (
            remote.get("active")
            or not local_db.is_file()
            or int(remote_meta.get("writer_epoch_ms") or 0) > int(local_meta.get("writer_epoch_ms") or 0)
        )
        if should_pull:
            return pull_from_peer(best_peer, allow_active_peer=bool(remote.get("active")), quiet=args.quiet)
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
