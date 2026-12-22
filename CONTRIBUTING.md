# Contributing

Thanks for considering a contribution. This is a small focused project — please keep that in mind when scoping changes.

## Ground rules

- Be respectful. See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- One thing per pull request. Big multi-concern PRs will be asked to split.
- Discuss large changes in an issue before writing code.

## What we welcome

- Bug fixes
- Support for new Proton Bridge versions (bump the version ARG, verify it still builds)
- Improved error messages and troubleshooting guidance
- Documentation improvements
- Security hardening

## What we're unlikely to merge

- Support for non-amd64 architectures (we can't test them)
- Additional email providers (use a different project for that)
- GUI or web UI overlays

## Development setup

You need Docker + Docker Compose v2 and a ProtonMail test account.

```bash
git clone https://github.com/niels-emmer/protonbridge-mcp
cd protonbridge-mcp
cp .env.example .env
# edit .env with your test credentials
docker compose build
docker compose run --rm -it bridge /first-run.sh
docker compose up -d
```

The MCP server is at `http://<LAN_IP>:3000` (or `http://localhost:3000` if you set `LAN_IP=127.0.0.1`).

### Testing the MCP server

A quick sanity check using the MCP Python SDK (must be installed in your environment):

```python
import asyncio, json
from mcp.client.session import ClientSession
from mcp.client.sse import sse_client

async def smoke_test():
    headers = {"Authorization": "Bearer YOUR_API_KEY"}
    async with sse_client("http://<LAN_IP>:3000/sse", headers=headers) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            tools = await session.list_tools()
            print([t.name for t in tools.tools])
            result = await session.call_tool("list_folders", {})
            print(result.content[0].text)

asyncio.run(smoke_test())
```

## Submitting a pull request

1. Fork the repo and create a branch from `main`.
2. Make your change. Keep commits focused.
3. Verify `docker compose build` succeeds cleanly.
4. Open a pull request against `main` with a clear description of what and why.

## Reporting bugs

Open a GitHub issue. Include:

- Your OS and Docker version (`docker --version`, `docker compose version`)
- The Proton Bridge version you're using (see `bridge/Dockerfile`)
- Relevant logs (`docker logs protonbridge`, `docker logs protonbridge-mcp`)
- Steps to reproduce
