#!/bin/bash
# Proton Bridge MCP — first-time setup helper
set -e

cd "$(dirname "$0")"

RED='\033[0;31m'; YELLOW='\033[1;33m'; GREEN='\033[0;32m'; NC='\033[0m'

echo -e "${YELLOW}=== Proton Bridge MCP Setup ===${NC}"
echo ""

# ── 1. Create .env if missing ────────────────────────────────────────────────
if [ ! -f .env ]; then
    cp .env.example .env
    echo -e "${YELLOW}Created .env from .env.example — edit it before continuing.${NC}"

    # Auto-detect LAN IP
    LAN_IP=$(ip -4 addr show scope global | grep -oP '(?<=inet )\d+\.\d+\.\d+\.\d+' | grep -v '^127\.' | head -1)
    if [ -n "$LAN_IP" ]; then
        sed -i "s/192\.168\.1\.x/$LAN_IP/" .env
        echo -e "  Detected LAN IP: ${GREEN}${LAN_IP}${NC} (set in .env)"
    fi

    # Generate a random API key
    API_KEY=$(openssl rand -hex 32 2>/dev/null || python3 -c "import secrets; print(secrets.token_hex(32))")
    sed -i "s/^MCP_API_KEY=changeme/MCP_API_KEY=${API_KEY}/" .env
    echo -e "  Generated MCP_API_KEY: ${GREEN}${API_KEY}${NC} (set in .env)"

    echo ""
    echo -e "${RED}ACTION REQUIRED:${NC}"
    echo "  Edit .env and set BRIDGE_EMAIL to your Proton account email."
    echo "  BRIDGE_PASSWORD will be set after the next step."
    echo ""
    read -p "Press Enter after editing .env to continue..."
fi

# ── 2. Build images ──────────────────────────────────────────────────────────
echo -e "${YELLOW}Building Docker images...${NC}"
docker compose build

# ── 3. First-run Bridge login ────────────────────────────────────────────────
echo ""
echo -e "${YELLOW}Starting Proton Bridge for initial login...${NC}"
echo ""
echo "This opens an interactive CLI. Follow the prompts:"
echo "  1. Type:  login"
echo "  2. Enter your Proton credentials (+ 2FA if enabled)"
echo "  3. After login, type:  info"
echo "     → Copy the 'Password' value — this is your BRIDGE_PASSWORD"
echo "  4. Type:  exit"
echo ""
read -p "Press Enter to start the Bridge CLI..."

docker compose run --rm -it bridge /first-run.sh

echo ""
echo -e "${YELLOW}Update BRIDGE_PASSWORD in .env with the password shown above.${NC}"
read -p "Press Enter after updating BRIDGE_PASSWORD..."

# ── 4. Start everything ──────────────────────────────────────────────────────
echo ""
echo -e "${YELLOW}Starting services...${NC}"
docker compose up -d

echo ""
echo -e "${GREEN}=== Done! ===${NC}"
echo ""
source .env 2>/dev/null || true
LAN_IP_VAL="${LAN_IP:-localhost}"
PORT_VAL="${MCP_PORT:-3000}"
KEY_VAL="${MCP_API_KEY:-<your key>}"

echo "MCP server: http://${LAN_IP_VAL}:${PORT_VAL}/sse"
echo ""
echo "Claude Desktop / Claude Code config (~/.claude.json):"
cat <<JSON
{
  "mcpServers": {
    "protonmail": {
      "type": "sse",
      "url": "http://${LAN_IP_VAL}:${PORT_VAL}/sse",
      "headers": {
        "Authorization": "Bearer ${KEY_VAL}"
      }
    }
  }
}
JSON
