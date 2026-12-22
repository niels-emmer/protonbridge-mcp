# AGENTS.md — protonbridge-mcp

Guidance for AI agents working in this repository.

## What this is

A self-hosted ProtonMail MCP server. Two Docker containers:

- `bridge` — Proton Bridge (pinned 3.27.2), IMAP/SMTP on the internal network.
- `mcp` — Python MCP server over SSE with Bearer-token auth, LAN-bound.

Single-user, LAN-only. Not internet-hardened. See `SECURITY.md` for the threat
model and accepted risks.

## Layout

```
bridge/          Proton Bridge container (Dockerfile, entrypoint.sh, first-run.sh)
mcp/             MCP server (server.py, requirements.txt, tests/)
docs/diagrams/   generated architecture diagram (spec in src/, rendered SVG)
docs/decision-log.md
API.md           machine-readable endpoint + tool reference
CHANGELOG.md
```

## Commands

```bash
# unit tests (no network, no Bridge required)
cd mcp && python -m unittest discover -s tests -v

# lint
ruff check mcp/server.py

# build + run
docker compose build
docker compose up -d

# first-run Proton login (one-time)
docker compose run --rm -it bridge /first-run.sh
```

## Conventions

- **Tests** live in `mcp/tests/` and use `unittest` (not pytest). Run them from
  `mcp/` so `import server` resolves.
- **Lint** is `ruff` with `ruff.toml` (`E,F,W`, line-length 110, `E501` ignored).
- **Diagrams** are generated: edit `docs/diagrams/src/architecture.diagram.json`,
  then regenerate with `docs/diagrams/tools/spec-to-diagram.mjs` and render the
  SVG. Do not hand-edit the `.excalidraw`.
- **Docs** are part of done: a change that alters a fact the README states
  updates the README in the same change.

## Gotchas

- **`mcp-state` volume ownership.** The `mcp` container runs as uid 10001. A
  named volume created by an older (root) container is root-owned, so the ntfy
  watcher cannot write state (`Permission denied: '/app/state/notify_state.json.tmp'`).
  Fix once:
  ```bash
  docker run --rm -v protonbridge_mcp-state:/s alpine chown -R 10001:999 /s
  docker compose restart mcp
  ```
- **`mcp/` shadows the `mcp` package.** Running tests from the repo root without
  the venv installed makes `import mcp` resolve to the local `mcp/` folder. Run
  from `mcp/` or use a venv with `mcp` installed.
- **`BRIDGE_PASSWORD`** is the Bridge-generated IMAP password (from `info` in
  first-run), not the Proton login password.
- **`LAN_IP`** must be set; the default `127.0.0.1` is localhost-only. Do not
  use `0.0.0.0` on a host with a public interface.
- **The MCP client is trusted.** Prompt injection in email content can trigger
  `send_message` / `delete_message`. Documented in `SECURITY.md`.

## Security

- Never commit `.env` (gitignored) or real credentials.
- Bearer token on every request except `/health`; constant-time compare.
- IMAP UID/folder validation and header-injection guards are in `mcp/server.py`.
