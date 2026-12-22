#!/bin/bash
# First-run interactive setup for Proton Bridge inside Docker.
# Run once: docker compose run --rm -it bridge /first-run.sh

set -e

BRIDGE="/usr/lib/protonmail/bridge/bridge"
GPG_KEY_FILE="/root/.gnupg/bridge-key-id"

echo ""
echo "=== Proton Bridge First-Run Setup ==="
echo ""

# ── Set up pass keychain (required by Bridge to store credentials) ───────────
if [ ! -f "$GPG_KEY_FILE" ]; then
    echo "Initialising pass keychain (one-time setup)..."

    # Generate a no-passphrase GPG key for the credential store
    cat > /tmp/gpg-batch.txt << 'EOF'
%no-protection
Key-Type: RSA
Key-Length: 2048
Subkey-Type: RSA
Subkey-Length: 2048
Name-Real: Proton Bridge
Name-Email: bridge@localhost
Expire-Date: 0
%commit
EOF

    gpg --batch --generate-key /tmp/gpg-batch.txt 2>&1 | grep -v "^$" || true
    rm -f /tmp/gpg-batch.txt

    GPG_KEY_ID=$(gpg --list-keys --keyid-format LONG bridge@localhost 2>/dev/null \
        | awk '/^pub/{print $2}' | cut -d'/' -f2 | head -1)

    if [ -z "$GPG_KEY_ID" ]; then
        echo "ERROR: Failed to generate GPG key."
        exit 1
    fi

    echo "$GPG_KEY_ID" > "$GPG_KEY_FILE"
    echo "GPG key: $GPG_KEY_ID"

    pass init "$GPG_KEY_ID"
    echo "pass initialised."
    echo ""
fi

export PASSWORD_STORE_DIR=/root/.password-store

echo "Commands:"
echo "  login    → add your Proton account"
echo "  info     → show bridge IMAP password (copy it for BRIDGE_PASSWORD in .env)"
echo "  exit     → quit"
echo ""
read -p "Press Enter to start the Bridge CLI..."
echo ""

exec "$BRIDGE" --cli
