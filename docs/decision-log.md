# Decision log

Architecture and workflow decisions for protonbridge-mcp. Newest first.

## 2026-12-22 — LAN-only, no TLS on the internal network

The MCP server binds to `LAN_IP` (default `127.0.0.1`) and is explicitly not
internet-hardened. IMAP/SMTP between the `mcp` and `bridge` containers is plain
TCP on a Docker-internal network. Accepted risk: both containers run on the same
host, and encrypting loopback traffic adds complexity with no meaningful benefit.
See `SECURITY.md`.

## 2026-12-22 — Bearer-token auth, `/health` exempt

Every request except `/health` requires `Authorization: Bearer <MCP_API_KEY>`,
compared with `hmac.compare_digest`. `/health` is unauthenticated so a liveness
probe works without a token.

## 2026-12-22 — The MCP client is trusted

The AI assistant connected to the server can call any tool, including
`send_message` and `delete_message`. Prompt injection in email content can cause
the assistant to invoke these tools; the server does not distinguish
human-initiated from model-initiated calls. Documented in `SECURITY.md`.

## 2026-12-22 — ntfy is optional and off by default

The new-mail watcher only starts when `NTFY_ENABLED=true`. A public ntfy topic
publishes sender and subject to anyone who knows the topic name, so the README
warns to use an authenticated topic or a self-hosted instance for real mail.

## 2026-12-22 — Non-root `mcp` container

The `mcp` container runs as uid 10001 (`mcp`), with `/app` and `/app/state`
owned by that user. The `bridge` container stays root because Proton Bridge
expects `$HOME` and a system keychain.

## 2026-12-22 — Generated diagrams

The architecture diagram is generated from
`docs/diagrams/src/architecture.diagram.json` and rendered to SVG; the
`.excalidraw` file is not hand-edited. See `docs/diagrams/README.md`.
