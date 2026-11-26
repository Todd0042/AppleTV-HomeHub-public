#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/service_common.sh
source "$DIR/deploy/service_common.sh"

SKIP_PUSH=0
for arg in "$@"; do
    case "$arg" in
        --no-push)
            SKIP_PUSH=1
            ;;
        *)
            echo "Unknown argument: $arg (usage: ./stop.sh [--no-push])" >&2
            exit 2
            ;;
    esac
done

if systemctl --user list-unit-files "$SERVICE_NAME" --no-legend 2>/dev/null | grep -q "$SERVICE_NAME"; then
    if systemctl --user is-active --quiet "$SERVICE_NAME"; then
        echo "Stopping $SERVICE_NAME..."
        systemctl --user stop "$SERVICE_NAME"
    fi
fi

stop_unmanaged_process

SYNC_PEER="$(read_sync_peer)"
if [[ "$SKIP_PUSH" -eq 0 ]] && [[ -n "$SYNC_PEER" ]]; then
    /usr/bin/python3 "$APP_DIR/deploy/sync_db.py" push --quiet || true
fi

echo "AppleTV-HomeHub stopped."
