#!/usr/bin/env bash
# Shared configuration and process helpers for start.sh, stop.sh, restart.sh, and sync-db.sh.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SERVICE_NAME="appletv-homehub.service"
SYNC_SERVICE_NAME="appletv-homehub-dbsync.service"
SYNC_TIMER_NAME="appletv-homehub-dbsync.timer"
USER_SYSTEMD_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT_DEST="$USER_SYSTEMD_DIR/$SERVICE_NAME"
UNIT_TEMPLATE="$APP_DIR/deploy/$SERVICE_NAME"
SYNC_SERVICE_DEST="$USER_SYSTEMD_DIR/$SYNC_SERVICE_NAME"
SYNC_SERVICE_TEMPLATE="$APP_DIR/deploy/$SYNC_SERVICE_NAME"
SYNC_TIMER_DEST="$USER_SYSTEMD_DIR/$SYNC_TIMER_NAME"
SYNC_TIMER_TEMPLATE="$APP_DIR/deploy/$SYNC_TIMER_NAME"
SYNC_CONFIG_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/appletv-homehub/sync.env"

read_env_var() {
    local key="$1"
    local val="${!key:-}"
    if [[ -n "$val" ]]; then
        echo "$val"
        return 0
    fi
    local file raw
    for file in "$APP_DIR/.env" "$SYNC_CONFIG_FILE"; do
        if [[ -f "$file" ]]; then
            raw="$(grep -E "^${key}=" "$file" | tail -n 1 | cut -d= -f2- || true)"
            raw="${raw%\"}"
            raw="${raw#\"}"
            raw="${raw%\'}"
            raw="${raw#\'}"
            if [[ -n "$raw" ]]; then
                echo "$raw"
                return 0
            fi
        fi
    done
    echo ""
}

read_homehub_port() {
    local raw
    raw="$(read_env_var HOMEHUB_PORT)"
    if [[ "$raw" =~ ^[0-9]+$ ]]; then
        echo "$raw"
    else
        echo "8484"
    fi
}

read_sync_peer() {
    local multi single
    multi="$(read_env_var HOMEHUB_SYNC_PEERS)"
    if [[ -n "$multi" ]]; then
        echo "$multi"
        return 0
    fi
    single="$(read_env_var HOMEHUB_SYNC_PEER)"
    echo "$single"
}

render_unit_template() {
    local template="$1"
    sed -e "s|%h/AppleTV-HomeHub|$APP_DIR|g" -e "s|%h/GitHub/AppleTV-HomeHub|$APP_DIR|g" "$template"
}

install_db_sync_timer() {
    mkdir -p "$USER_SYSTEMD_DIR"
    local rendered_sync_svc rendered_sync_timer changed=0
    rendered_sync_svc="$(render_unit_template "$SYNC_SERVICE_TEMPLATE")"
    rendered_sync_timer="$(cat "$SYNC_TIMER_TEMPLATE")"

    if [[ ! -f "$SYNC_SERVICE_DEST" ]] || [[ "$(cat "$SYNC_SERVICE_DEST")" != "$rendered_sync_svc" ]]; then
        printf '%s\n' "$rendered_sync_svc" > "$SYNC_SERVICE_DEST"
        changed=1
    fi
    if [[ ! -f "$SYNC_TIMER_DEST" ]] || [[ "$(cat "$SYNC_TIMER_DEST")" != "$rendered_sync_timer" ]]; then
        printf '%s\n' "$rendered_sync_timer" > "$SYNC_TIMER_DEST"
        changed=1
    fi
    if [[ "$changed" -eq 1 ]]; then
        systemctl --user daemon-reload
        echo "Installed DB sync units ($SYNC_SERVICE_NAME + $SYNC_TIMER_NAME)."
    fi
    if ! systemctl --user is-enabled --quiet "$SYNC_TIMER_NAME" 2>/dev/null; then
        systemctl --user enable "$SYNC_TIMER_NAME" >/dev/null
        echo "Enabled $SYNC_TIMER_NAME."
    fi
    if ! systemctl --user is-active --quiet "$SYNC_TIMER_NAME"; then
        systemctl --user start "$SYNC_TIMER_NAME"
        echo "Started $SYNC_TIMER_NAME (DB sync timer only; main server unchanged)."
    fi
}

find_repo_server_pids() {
    local pid
    for pid in $(pgrep -f "backend\.app\.main" || true); do
        if [[ "$pid" != "$$" ]] && [[ "$(readlink -f "/proc/$pid/cwd" 2>/dev/null || true)" == "$APP_DIR" ]]; then
            echo "$pid"
        fi
    done
}

stop_unmanaged_process() {
    local pids
    pids="$(find_repo_server_pids | tr '\n' ' ' | xargs echo -n || true)"
    if [[ -z "$pids" ]]; then
        return 0
    fi
    echo "Stopping unmanaged AppleTV-HomeHub process ($pids)..."
    # shellcheck disable=SC2086
    kill -TERM $pids 2>/dev/null || true
    for _ in {1..20}; do
        sleep 0.25
        pids="$(find_repo_server_pids | tr '\n' ' ' | xargs echo -n || true)"
        [[ -z "$pids" ]] && return 0
    done
    # shellcheck disable=SC2086
    kill -KILL $pids 2>/dev/null || true
}
