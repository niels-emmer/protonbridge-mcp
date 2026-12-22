# protonbridge-mcp

> Expose your ProtonMail inbox as an [MCP](https://modelcontextprotocol.io/) server, so AI assistants can read and send email on your behalf.

Runs entirely on your own hardware. Nothing leaves your network except to Proton's servers.

```
┌─────────────────────────────┐       LAN
│  Claude / MCP client        │◄────────────────────────┐
└─────────────────────────────┘                         │
                                                        │ Bearer token
                                              ┌─────────┴──────────┐
                                              │  mcp container     │
                                              │  (Python / SSE)    │
                                              └─────────┬──────────┘
                                                        │ IMAP/SMTP
                                              ┌─────────┴──────────┐
                                              │  bridge container  │
                                              │  (Proton Bridge)   │
                                              └─────────┬──────────┘
                                                        │ HTTPS
                                                   Proton servers
```

ProtonMail is end-to-end encrypted, so a normal IMAP client cannot read it. Proton Bridge
runs locally, decrypts your mail, and exposes it as a local IMAP/SMTP server. This project
wraps that in a small MCP server so an AI assistant can list, search, read, send, move,
delete, and mark messages — all on your own LAN, behind a bearer token.

## Features

- **Eight MCP tools** — list folders, list/search messages, read a message, send, move, delete, mark read/unread.
- **LAN-only by default** — the MCP port binds to your `LAN_IP` (default `127.0.0.1`), never the public internet.
- **Bearer-token auth** — every request except `/health` requires `Authorization: Bearer <MCP_API_KEY>`.
- **Optional ntfy push notifications** — a background IMAP IDLE watcher posts new-mail alerts to an [ntfy](https://ntfy.sh) topic.
- **Self-contained** — two Docker containers, no external services beyond Proton and (optionally) ntfy.

## Tech stack

- **Python 3.12** — MCP server (`mcp==2.4.0`, `uvicorn==0.58.0`, `starlette==1.11.2`)
- **Proton Bridge 3.27.2** — pinned in `bridge/Dockerfile`
- **Docker Compose v2** — two services on an internal bridge network

## Quick start

### Prerequisites

- Docker + Docker Compose v2
- A ProtonMail account (free tier works)
- x86-64 Linux host (Proton Bridge ships an `amd64` `.deb` only)

### 1. Clone and configure

```bash
git clone https://github.com/niels-emmer/protonbridge-mcp
cd protonbridge-mcp
cp .env.example .env
```

Edit `.env`:

```bash
# Your LAN IP — run: ip -4 addr show scope global | grep -oP '(?<=inet )\S+'
LAN_IP=192.168.1.x

# Your Proton account email
BRIDGE_EMAIL=you@proton.me

# Leave BRIDGE_PASSWORD blank for now — you'll fill it in after first-run
BRIDGE_PASSWORD=

# Generate a random key: openssl rand -hex 32
MCP_API_KEY=changeme
```

> **Shortcut:** `./setup.sh` automates steps 1–4 (creates `.env`, detects your LAN IP,
> generates `MCP_API_KEY`, builds, and runs the first-run login).

### 2. Build the images

```bash
docker compose build
```

This downloads and installs the Proton Bridge `.deb` (~86 MB) during the build.

### 3. First-run: log in to Proton

```bash
docker compose run --rm -it bridge /first-run.sh
```

This opens the Bridge interactive CLI. At the prompt:

```
> login
# enter your Proton email, password, and 2FA code if enabled

> info
# copy the "Password" value shown — this is your BRIDGE_PASSWORD

> exit
```

Set `BRIDGE_PASSWORD` in `.env` to the password you just copied.

### 4. Start everything

```bash
docker compose up -d
```

The bridge container takes ~15–30 seconds to sync. The MCP container waits for it to become healthy before starting.

### 5. Verify

```bash
curl -s http://<LAN_IP>:3000/health
# ok
```

Then connect your MCP client (see [Usage](#usage)).

## Configuration

All configuration lives in `.env` (copy from [`.env.example`](.env.example)).

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `LAN_IP` | yes | `127.0.0.1` | Host interface the MCP port binds to. Use your LAN IP; do **not** use `0.0.0.0` on a host with a public interface. |
| `MCP_PORT` | no | `3000` | Host port for the MCP server. |
| `BRIDGE_EMAIL` | yes | — | Your Proton account email. |
| `BRIDGE_PASSWORD` | yes | — | Bridge-generated IMAP password (from `info` in first-run), **not** your Proton login password. |
| `MCP_API_KEY` | yes | — | Bearer token for the MCP server. Generate with `openssl rand -hex 32`. |
| `NTFY_ENABLED` | no | `false` | Enable the new-mail ntfy watcher. |
| `NTFY_URL` | no | `https://ntfy.sh` | Base URL of your ntfy server (no trailing slash). |
| `NTFY_TOPIC` | no | — | Topic/channel name on the ntfy server. |
| `NTFY_USERNAME` | no | — | ntfy Basic-auth username. Leave empty for a public topic or a bearer token. |
| `NTFY_PASSWORD` | no | — | ntfy password, or a `tk_...` access token when `NTFY_USERNAME` is empty. |

## Usage

### Connect your MCP client

Add to your Claude Code config (`~/.claude.json`, or `.mcp.json` for project scope) or equivalent:

```json
{
  "mcpServers": {
    "protonmail": {
      "type": "sse",
      "url": "http://192.168.1.x:3000/sse",
      "headers": {
        "Authorization": "Bearer YOUR_MCP_API_KEY"
      }
    }
  }
}
```

Replace `192.168.1.x` with your `LAN_IP` and `YOUR_MCP_API_KEY` with the value from `.env`.

### The tools

| Tool | Description |
|---|---|
| `list_folders` | List all mailboxes |
| `list_messages` | Recent messages with metadata (newest first) |
| `get_message` | Full body + attachment list by UID |
| `search_messages` | IMAP search by TEXT / FROM / SUBJECT / TO / BODY |
| `send_message` | Compose and send via ProtonMail |
| `move_message` | Move between folders |
| `delete_message` | Trash a message |
| `mark_message` | Mark read / unread |

See [API.md](API.md) for the machine-readable endpoint and tool reference.

### ntfy push notifications

The MCP server can send a push notification via [ntfy](https://ntfy.sh) whenever a new email arrives in your ProtonMail inbox.

A background thread watches the ProtonMail Bridge IMAP `INBOX` using IMAP IDLE (falling back to 60-second polling if IDLE is not supported). When a new message arrives, an HTTP POST is sent to your ntfy topic containing:

```
Time: 2026-12-20 14:32:10 CET
From: Alice Example <alice@example.com>
Subject: Hello!
```

A UID high-water mark is persisted in a Docker volume (`mcp-state`) so the watcher never re-notifies on reconnect or service restart.

**Setup:**

1. Add to `.env`:

   ```bash
   NTFY_ENABLED=true
   NTFY_URL=https://ntfy.sh          # or your self-hosted instance
   NTFY_TOPIC=my-proton-alerts       # pick a unique topic name
   # Leave both empty for a public topic:
   NTFY_USERNAME=
   NTFY_PASSWORD=
   ```

2. Subscribe to the topic in the ntfy app (iOS / Android / web).

3. Restart the stack: `docker compose up -d`

> **Warning:** a public topic (no credentials) publishes sender addresses and
> subject lines to anyone who knows the topic name. For real mail, use an
> authenticated topic or a self-hosted ntfy instance.

**Authentication:**

| Scenario | Config |
|---|---|
| Public topic (no auth) | Leave `NTFY_USERNAME` and `NTFY_PASSWORD` empty |
| ntfy access token | Leave `NTFY_USERNAME` empty; set `NTFY_PASSWORD=tk_...` |
| Username + password | Set both `NTFY_USERNAME` and `NTFY_PASSWORD` |

Credentials are sent only in HTTP headers (Basic or Bearer), never in the URL.

## Repository structure

```
.
├── bridge/                 # Proton Bridge container
│   ├── Dockerfile          # Ubuntu 24.04 + Proton Bridge .deb (pinned version)
│   ├── entrypoint.sh       # starts Bridge, forwards IMAP/SMTP to the Docker network
│   └── first-run.sh        # one-time interactive login + pass keychain setup
├── mcp/                    # MCP server container
│   ├── Dockerfile          # python:3.12-slim
│   ├── requirements.txt    # pinned mcp / uvicorn / starlette
│   ├── server.py           # MCP tools, Bearer auth, ntfy watcher
│   └── tests/              # unit tests (unittest)
├── .github/workflows/ci.yml  # build, lint, unit tests, smoke test
├── docker-compose.yml      # bridge + mcp services, internal network
├── setup.sh                # optional first-time setup helper
├── API.md                  # machine-readable endpoint + tool reference
├── SECURITY.md             # threat model and accepted risks
├── CONTRIBUTING.md
├── CODE_OF_CONDUCT.md
└── LICENSE                 # MIT
```

## Scripts

| Command | What it does |
|---|---|
| `./setup.sh` | First-time helper: creates `.env`, detects LAN IP, generates `MCP_API_KEY`, builds, runs first-run login. |
| `docker compose build` | Build both images. |
| `docker compose up -d` | Start the stack. |
| `docker compose run --rm -it bridge /first-run.sh` | Interactive Proton login (one-time). |
| `docker compose logs -f` | Follow logs. |

## Testing

```bash
cd mcp
# Unit tests only (no network, no Bridge required):
python -m unittest discover -s tests -v
```

The suite covers the ntfy auth-header/body helpers, the UID deduplication logic, and the
Bearer-auth ASGI middleware. CI runs the same command plus a Docker build, `ruff` lint, and
an MCP tool-registration smoke test.

Live end-to-end ntfy send (requires `NTFY_*` vars and a running ntfy server):

```bash
cd mcp
NTFY_ENABLED=true NTFY_URL=https://ntfy.sh NTFY_TOPIC=my-test-topic \
BRIDGE_EMAIL=x BRIDGE_PASSWORD=y MCP_API_KEY=z \
python tests/test_ntfy.py --live
```

## Deployment

This is a single-host, LAN-only deployment: `docker compose up -d` on a machine that can
reach Proton's servers. The MCP port is published on `LAN_IP` only. See
[SECURITY.md](SECURITY.md) for the threat model and accepted risks.

## Security model

| Layer | Mechanism |
|---|---|
| Network | Docker port binding to `LAN_IP` (default `127.0.0.1`) — do not set `0.0.0.0` on a host with a public interface |
| Auth | HTTP Bearer token on every request except `/health` — `401` without it |
| Encryption at rest | Proton Bridge decrypts locally; message content is returned to the MCP client over plain HTTP on the LAN |
| Internal transport | IMAP/SMTP between containers is plain TCP on a Docker-internal network — no external exposure |

> **Note on the Bridge credential store:** Proton Bridge requires a system keychain to store your login session. On first run, the setup script creates a local GPG key and initialises `pass` inside the container. The pass store lives in a Docker volume; it is not encrypted (no passphrase on the GPG key) because the Docker volume itself is protected by host-OS permissions. If your host is compromised, so is the keystore. Standard server hardening applies.

## Updating Proton Bridge

The Bridge version is pinned in `bridge/Dockerfile`:

```dockerfile
ARG BRIDGE_VERSION=3.27.2
```

To update: change the version, then `docker compose build bridge && docker compose up -d bridge`.

## Troubleshooting

**Bridge container keeps restarting**  
Run `docker logs protonbridge` and look for keychain or auth errors. The most common cause is an expired or missing Proton session — re-run the first-run setup.

**MCP container exits immediately**  
Check that `BRIDGE_EMAIL`, `BRIDGE_PASSWORD`, and `MCP_API_KEY` are all set in `.env`.

**`421 Misdirected Request` from the SSE endpoint**  
You may be connecting from a client that doesn't send `Accept: text/event-stream`, or DNS rebinding protection is blocking your host. This is handled by `TransportSecuritySettings(enable_dns_rebinding_protection=False)` in `mcp/server.py` for LAN use — if you've customised the security settings, check there first.

**IMAP login failures**  
The `BRIDGE_PASSWORD` in `.env` is the Bridge-generated password, not your Proton login password. Re-run `docker compose run --rm -it bridge /first-run.sh`, type `info` at the prompt, and copy the password shown.

## Credits

- **[Proton Bridge](https://github.com/ProtonMail/proton-bridge)** — the local IMAP/SMTP
  bridge that makes ProtonMail readable by standard clients. This project wraps it; it does
  not modify it.
- **[Proton AG](https://proton.me/)** — the company behind ProtonMail and Proton Bridge.
  This is an **independent community project** and is **not affiliated with, endorsed by, or
  supported by Proton AG**. "Proton", "ProtonMail", and "Proton Bridge" are trademarks of
  Proton AG.
- **[OpenCode](https://opencode.ai/)** — the agentic coding environment used to build this
  project.
- **[DeepSeek V4.1 Flash](https://www.deepseek.com/)** — the model used for coding and
  review during development.
- **[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)** — the Model
  Context Protocol server library (`mcp`).
- **[ntfy](https://ntfy.sh/)** — optional push-notification service.
- **[Starlette](https://www.starlette.io/)** and **[Uvicorn](https://www.uvicorn.org/)** —
  the ASGI framework and server.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## Security policy

See [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
