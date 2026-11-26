# AppleTV-HomeHub Setup Templates & Multi-Instance Guide

Choose the deployment model that fits your home network—everything defaults cleanly to **standalone single-node mode** and scales seamlessly to **2, 3, or any number (`1..N`) of HA servers**.

## Templates

* [`single-node.env.example`](single-node.env.example) — Minimal config for running one always-on machine (mini-PC, desktop, laptop, or Raspberry Pi).
* [`multi-node-cluster.env.example`](multi-node-cluster.env.example) — Config template for running `2..N` servers with priority-ordered Active/Standby election, HTTP traffic redirection, LAN-witness split-brain prevention, floating `homehub.local` mDNS, and atomic SQLite snapshot replication across every standby peer.

## Quick Setup Checklist (1 or More Nodes)

1. **Keep secrets outside Git**: Copy a template to `~/.config/appletv-homehub/sync.env` with `chmod 600 ~/.config/appletv-homehub/sync.env` (never commit populated `.env`, `sync.env`, `homehub.db`, or `pyatv_storage.conf`).
2. **Assign per-node priority (for 2+ instances)**: Set `HOMEHUB_NODE_PRIORITY=10` on your preferred primary server, `20` on secondary, `30` on tertiary, and so on. Self entries in `HOMEHUB_SYNC_PEERS` / `HOMEHUB_CLUSTER_PEERS` are filtered automatically, so all nodes can share the exact same peer list.
3. **Passwordless SSH (for 2+ instances DB sync)**:
   ```bash
   ssh-keygen -t ed25519
   ssh-copy-id user@node2.local
   ssh-copy-id user@node3.local
   ```
4. **Systemd user service & boot persistence**:
   ```bash
   ./start.sh
   sudo loginctl enable-linger "$USER"
   ```
5. **Check cluster & replication health anytime**:
   ```bash
   ./sync-db.sh status
   ```
