"""
Tests for the BearerAuth ASGI middleware.

Run (no network, no Bridge required):
    cd mcp && python -m unittest tests.test_auth -v
"""

import os
import sys
import unittest

os.environ.setdefault("BRIDGE_EMAIL", "test@example.com")
os.environ.setdefault("BRIDGE_PASSWORD", "dummypassword")
os.environ.setdefault("MCP_API_KEY", "testkey")
os.environ.setdefault("NTFY_ENABLED", "false")

_mcp_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _mcp_dir not in sys.path:
    sys.path.insert(0, _mcp_dir)

from server import BearerAuth  # noqa: E402


class _Recorder:
    """Minimal ASGI app that records whether it was called."""

    def __init__(self):
        self.called = False

    async def __call__(self, scope, receive, send):
        self.called = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})


async def _run(scope, app):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    return sent


def _scope(path, headers=None, method="GET"):
    return {
        "type": "http",
        "method": method,
        "path": path,
        "headers": headers or [],
        "client": ("127.0.0.1", 12345),
    }


class TestBearerAuth(unittest.IsolatedAsyncioTestCase):
    async def test_health_is_unauthenticated(self):
        inner = _Recorder()
        sent = await _run(_scope("/health"), BearerAuth(inner))
        self.assertFalse(inner.called)
        self.assertEqual(sent[0]["status"], 200)

    async def test_missing_token_is_401(self):
        inner = _Recorder()
        sent = await _run(_scope("/sse"), BearerAuth(inner))
        self.assertFalse(inner.called)
        self.assertEqual(sent[0]["status"], 401)

    async def test_wrong_token_is_401(self):
        inner = _Recorder()
        sent = await _run(
            _scope("/sse", [(b"authorization", b"Bearer wrong")]), BearerAuth(inner)
        )
        self.assertFalse(inner.called)
        self.assertEqual(sent[0]["status"], 401)

    async def test_valid_token_passes_through(self):
        inner = _Recorder()
        sent = await _run(
            _scope("/sse", [(b"authorization", b"Bearer testkey")]), BearerAuth(inner)
        )
        self.assertTrue(inner.called)
        self.assertEqual(sent[0]["status"], 200)

    async def test_non_http_scope_passes_through(self):
        inner = _Recorder()
        await _run({"type": "lifespan"}, BearerAuth(inner))
        self.assertTrue(inner.called)


if __name__ == "__main__":
    unittest.main()
