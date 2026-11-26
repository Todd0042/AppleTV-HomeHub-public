#!/usr/bin/env bash
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/service_common.sh
source "$DIR/deploy/service_common.sh"

cmd="${1:-status}"
case "$cmd" in
    install-timer)
        install_db_sync_timer
        ;;
    status|push|pull|auto|preflight-start)
        exec /usr/bin/python3 "$APP_DIR/deploy/sync_db.py" "$@"
        ;;
    *)
        echo "Usage: ./sync-db.sh {status|push|pull|auto|install-timer} [--force]" >&2
        exit 2
        ;;
esac
