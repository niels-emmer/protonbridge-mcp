# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] — 2026-12-22

### Added

- MCP server exposing eight ProtonMail tools over SSE with Bearer-token auth:
  `list_folders`, `list_messages`, `get_message`, `search_messages`,
  `send_message`, `move_message`, `delete_message`, `mark_message`.
- Proton Bridge container (pinned to 3.27.2) with first-run login helper.
- Optional ntfy new-mail watcher (IMAP IDLE with polling fallback, persisted
  UID high-water mark).
- `API.md` machine-readable endpoint and tool reference.
- `docs/diagrams/architecture.excalidraw` + rendered SVG.
- Unit tests for the ntfy helpers, UID deduplication, and Bearer-auth middleware.
- CI: Docker build, ruff lint, unit tests, MCP tool-registration smoke test.

### Security

- Bearer token on every request except `/health`; constant-time comparison.
- IMAP UID/folder validation and header-injection guards.
- Non-root `mcp` container (uid 10001).
- SHA-pinned GitHub Actions; Proton Bridge `.deb` SHA256 verification and
  amd64 architecture guard.
