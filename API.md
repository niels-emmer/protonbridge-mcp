# protonbridge-mcp API

> Machine-readable description for agent integration. Keep this file current — agents read it instead of probing the service.

Base URL: `http://<LAN_IP>:<MCP_PORT>` (default port `3000`)
Auth: Bearer token in the `Authorization` header (`Authorization: Bearer <MCP_API_KEY>`)
Transport: MCP over SSE (Server-Sent Events)

This is an [MCP](https://modelcontextprotocol.io/) server. It exposes **tools**, not
REST resources. The HTTP surface is the MCP SSE transport; the actual API is the
set of MCP tools listed below.

## HTTP endpoints

### GET /health

Liveness probe. **No auth required.** Returns `200` with body `ok`.

```bash
curl -s http://<LAN_IP>:3000/health
# ok
```

### GET /sse

Opens the MCP SSE stream. Requires the Bearer token. On success the server
sends an `endpoint` event containing the session-specific message URL:

```
event: endpoint
data: /messages/?session_id=<uuid>
```

```bash
curl -N -H "Authorization: Bearer $MCP_API_KEY" http://<LAN_IP>:3000/sse
```

Without a valid token the server returns `401 Unauthorized`.

### POST /messages/?session_id=<uuid>

MCP JSON-RPC message endpoint. The `session_id` comes from the `endpoint` event
on the SSE stream. Requires the Bearer token. Returns `202 Accepted`.

## MCP tools

All tools return a JSON-encoded string. Call them through an MCP client
(`mcp.client.sse.sse_client` + `ClientSession`), not with raw curl.

| Tool | Parameters | Returns |
|---|---|---|
| `list_folders` | — | JSON array of folder names |
| `list_messages` | `folder` (default `INBOX`), `limit` (default 20, max 100), `unread_only` (default false) | JSON array of `{uid, subject, from, to, date, seen}` |
| `get_message` | `uid`, `folder` (default `INBOX`) | JSON object `{uid, subject, from, to, cc, date, body, content_type, attachments}` |
| `search_messages` | `query`, `folder` (default `INBOX`), `field` (default `TEXT`; one of `TEXT`, `FROM`, `SUBJECT`, `TO`, `BODY`), `limit` (default 20, max 50) | JSON array of message headers |
| `send_message` | `to`, `subject`, `body`, `cc` (optional), `bcc` (optional) | Confirmation string |
| `move_message` | `uid`, `dest_folder`, `source_folder` (default `INBOX`) | Confirmation string |
| `delete_message` | `uid`, `folder` (default `INBOX`) | Confirmation string (moves to Trash) |
| `mark_message` | `uid`, `folder` (default `INBOX`), `read` (default true) | Confirmation string |

### Example: list folders

```python
import asyncio
from mcp.client.session import ClientSession
from mcp.client.sse import sse_client

async def main():
    headers = {"Authorization": "Bearer YOUR_MCP_API_KEY"}
    async with sse_client("http://<LAN_IP>:3000/sse", headers=headers) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            result = await session.call_tool("list_folders", {})
            print(result.content[0].text)

asyncio.run(main())
```

## Conventions

- **Auth**: every request except `/health` requires `Authorization: Bearer <MCP_API_KEY>`.
  A missing or wrong token returns `401 Unauthorized`.
- **Errors**: `get_message` returns `{"error": "Message not found"}` when a UID
  is missing; other tools return plain confirmation strings or raise. Invalid
  UIDs (non-numeric) and folder names containing control characters are rejected.
- **Limits**: `list_messages` caps `limit` at 100; `search_messages` caps it at 50.
- **Idempotency**: read tools (`list_*`, `get_message`, `search_messages`) are safe
  to retry. `send_message` is **not** idempotent — retrying sends a duplicate.
- **Network**: the server binds to `LAN_IP` only (Docker port mapping). It is not
  reachable from the internet.
