#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/service_common.sh
source "$DIR/deploy/service_common.sh"

TAKEOVER=0
for arg in "$@"; do
    case "$arg" in
        --takeover)
            TAKEOVER=1
            ;;
        *)
            echo "Unknown argument: $arg (usage: ./start.sh [--takeover])" >&2
            exit 2
            ;;
    esac
done

if [[ ! -x "$APP_DIR/.venv/bin/python" ]]; then
    echo "Error: Python environment not found at $APP_DIR/.venv/bin/python" >&2
    exit 1
fi

if [[ ! -f "$APP_DIR/frontend/dist/index.html" ]]; then
    echo "Error: Built frontend not found at $APP_DIR/frontend/dist/index.html (run: cd frontend && npm run build)" >&2
    exit 1
fi

SYNC_PEER="$(read_sync_peer)"
if [[ -n "$SYNC_PEER" ]]; then
    install_db_sync_timer
    if [[ "$TAKEOVER" -eq 1 ]]; then
        if systemctl --user is-active --quiet "$SERVICE_NAME"; then
            systemctl --user stop "$SERVICE_NAME"
        fi
        /usr/bin/python3 "$APP_DIR/deploy/sync_db.py" preflight-start --takeover
    elif ! systemctl --user is-active --quiet "$SERVICE_NAME"; then
        /usr/bin/python3 "$APP_DIR/deploy/sync_db.py" preflight-start
    fi
fi

mkdir -p "$USER_SYSTEMD_DIR"
rendered_unit="$(render_unit_template "$UNIT_TEMPLATE")"
if [[ ! -f "$UNIT_DEST" ]] || [[ "$(cat "$UNIT_DEST")" != "$rendered_unit" ]]; then
    printf '%s\n' "$rendered_unit" > "$UNIT_DEST"
    echo "Installed user systemd unit at $UNIT_DEST"
    systemctl --user daemon-reload
fi

if ! systemctl --user is-enabled --quiet "$SERVICE_NAME" 2>/dev/null; then
    systemctl --user enable "$SERVICE_NAME" >/dev/null
    echo "Enabled $SERVICE_NAME for automatic startup."
fi

if systemctl --user is-active --quiet "$SERVICE_NAME"; then
    echo "$SERVICE_NAME is already running."
else
    stop_unmanaged_process
    systemctl --user start "$SERVICE_NAME"
fi

PORT="$(read_homehub_port)"
HEALTH_URL="http://127.0.0.1:${PORT}/api/health"
for _ in {1..40}; do
    HEALTH_JSON="$("$APP_DIR/.venv/bin/python" -c "import json, urllib.request; d=json.loads(urllib.request.urlopen('$HEALTH_URL', timeout=1).read()); print(d.get('role','active'))" 2>/dev/null || true)"
    if [[ -n "$HEALTH_JSON" ]]; then
        echo "AppleTV-HomeHub service is running in ${HEALTH_JSON^^} mode at http://localhost:${PORT}"
        echo "Logs: journalctl --user -u $SERVICE_NAME -f"
        exit 0
    fi
    sleep 0.25
done

echo "Error: $SERVICE_NAME failed to respond at $HEALTH_URL" >&2
systemctl --user status "$SERVICE_NAME" --no-pager -l || true
exit 1
