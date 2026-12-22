#!/bin/bash
set -e

# If a specific command was passed (e.g. /first-run.sh), run it directly
if [ $# -gt 0 ]; then
    exec "$@"
fi

BRIDGE_CFG="${HOME}/.config/protonmail"
BRIDGE="/usr/lib/protonmail/bridge/bridge"

# Wait for first-run setup if no accounts are configured
if [ ! -d "${BRIDGE_CFG}" ] || [ -z "$(ls -A "${BRIDGE_CFG}" 2>/dev/null)" ]; then
    echo ""
    echo "======================================================="
    echo " Proton Bridge is not configured yet."
    echo ""
    echo " Run first-time setup in a new terminal:"
    echo "   docker compose run --rm -it bridge /first-run.sh"
    echo "======================================================="
    echo ""
    while [ ! -d "${BRIDGE_CFG}" ] || [ -z "$(ls -A "${BRIDGE_CFG}" 2>/dev/null)" ]; do
        sleep 5
    done
    echo "Config detected — starting Bridge..."
fi

# Forward Bridge's localhost-only IMAP/SMTP to the Docker network interface
# (Bridge binds to 127.0.0.1; MCP container needs to reach it by hostname)
socat TCP-LISTEN:12143,fork,reuseaddr,bind=0.0.0.0 TCP:127.0.0.1:1143 &
socat TCP-LISTEN:12025,fork,reuseaddr,bind=0.0.0.0 TCP:127.0.0.1:1025 &

export PASSWORD_STORE_DIR=/root/.password-store
exec "$BRIDGE" --noninteractive
