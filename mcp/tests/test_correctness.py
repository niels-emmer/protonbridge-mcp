"""
Tests for the correctness fixes: store return codes, ntfy reconnect backfill,
state validation, and newline sanitization.

Run (no network, no Bridge required):
    cd mcp && python -m unittest tests.test_correctness -v
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("BRIDGE_EMAIL", "test@example.com")
os.environ.setdefault("BRIDGE_PASSWORD", "dummypassword")
os.environ.setdefault("MCP_API_KEY", "dummyapikey")
os.environ.setdefault("NTFY_ENABLED", "false")
os.environ.setdefault("NTFY_URL", "https://ntfy.example.com")
os.environ.setdefault("NTFY_TOPIC", "test-topic")
os.environ.setdefault("NTFY_USERNAME", "")
os.environ.setdefault("NTFY_PASSWORD", "")

_mcp_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _mcp_dir not in sys.path:
    sys.path.insert(0, _mcp_dir)

import server  # noqa: E402


class _FakeIMAP:
    """Minimal IMAP stub recording uid() calls and returning a scripted status."""

    def __init__(self, store_status="OK", copy_status="OK"):
        self.store_status = store_status
        self.copy_status = copy_status
        self.calls = []

    def uid(self, command, *args):
        self.calls.append((command, args))
        if command == "store":
            return self.store_status, []
        if command == "copy":
            return self.copy_status, []
        return "OK", []

    def select(self, *args, **kwargs):
        return "OK", []

    def list(self):
        return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\Trash) "/" "Trash"']

    def expunge(self):
        return "OK", []


class _FakeConn:
    """Context manager wrapping a _FakeIMAP, for patching imap_conn."""

    def __init__(self, imap):
        self.imap = imap

    def __enter__(self):
        return self.imap

    def __exit__(self, *exc):
        return False


class TestStoreReturnCodes(unittest.TestCase):
    def test_move_reports_store_failure(self):
        imap = _FakeIMAP(store_status="NO")
        with mock.patch.object(server, "imap_conn", return_value=_FakeConn(imap)):
            result = server._move_message("42", "INBOX", "Archive")
        self.assertIn("failed to mark", result.lower())

    def test_delete_reports_store_failure(self):
        imap = _FakeIMAP(store_status="NO")
        with mock.patch.object(server, "imap_conn", return_value=_FakeConn(imap)):
            result = server._delete_message("42", "INBOX")
        self.assertIn("failed to mark", result.lower())

    def test_mark_reports_store_failure(self):
        imap = _FakeIMAP(store_status="NO")
        with mock.patch.object(server, "imap_conn", return_value=_FakeConn(imap)):
            result = server._mark_message("42", "INBOX", True)
        self.assertIn("failed to mark", result.lower())

    def test_move_succeeds_when_store_ok(self):
        imap = _FakeIMAP()
        with mock.patch.object(server, "imap_conn", return_value=_FakeConn(imap)):
            result = server._move_message("42", "INBOX", "Archive")
        self.assertIn("Moved", result)


class TestNtfySanitize(unittest.TestCase):
    def test_newlines_collapsed_in_body(self):
        body = server._ntfy_format_body("Hello\nWorld", "a@b.c", "T")
        self.assertEqual(len(body.splitlines()), 3)

    def test_newlines_collapsed_in_sender(self):
        body = server._ntfy_format_body("S", "a\r\nb@c.d", "T")
        self.assertEqual(len(body.splitlines()), 3)

    def test_sanitize_strips_crlf(self):
        self.assertEqual(server._ntfy_sanitize("a\r\nb"), "a  b")


class TestLoadNtfyState(unittest.TestCase):
    def test_non_dict_returns_empty(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write("[]")
            path = f.name
        try:
            with mock.patch.object(server, "NTFY_STATE_FILE", path):
                self.assertEqual(server._load_ntfy_state(), {})
        finally:
            os.unlink(path)

    def test_missing_file_returns_empty(self):
        with mock.patch.object(server, "NTFY_STATE_FILE", "/nonexistent/state.json"):
            self.assertEqual(server._load_ntfy_state(), {})

    def test_valid_dict_returned(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            f.write('{"high_water_uid": 5}')
            path = f.name
        try:
            with mock.patch.object(server, "NTFY_STATE_FILE", path):
                self.assertEqual(server._load_ntfy_state(), {"high_water_uid": 5})
        finally:
            os.unlink(path)


class TestReconnectBackfill(unittest.TestCase):
    def test_backfill_notifies_messages_above_mark(self):
        state = {"uidvalidity": "1", "high_water_uid": 10}
        posted = []

        def fake_post(subject, sender, timestamp):
            posted.append(subject)

        with mock.patch.object(server, "_ntfy_post", side_effect=fake_post), \
             mock.patch.object(server, "_fetch_new_messages_since",
                               return_value=[{"uid": "11", "subject": "new", "from": "a"},
                                             {"uid": "12", "subject": "newer", "from": "b"}]), \
             mock.patch.object(server, "_save_ntfy_state"):
            server._ntfy_notify_new_messages(state)

        self.assertEqual(posted, ["new", "newer"])
        self.assertEqual(state["high_water_uid"], 12)

    def test_backfill_skips_messages_at_or_below_mark(self):
        state = {"uidvalidity": "1", "high_water_uid": 10}
        posted = []

        with mock.patch.object(server, "_ntfy_post", side_effect=lambda **kw: posted.append(kw)), \
             mock.patch.object(server, "_fetch_new_messages_since",
                               return_value=[{"uid": "9", "subject": "old", "from": "a"},
                                             {"uid": "10", "subject": "old", "from": "b"}]), \
             mock.patch.object(server, "_save_ntfy_state"):
            server._ntfy_notify_new_messages(state)

        self.assertEqual(posted, [])
        self.assertEqual(state["high_water_uid"], 10)


if __name__ == "__main__":
    unittest.main()
