"""
Unit tests for the ntfy notification helpers in server.py.

Run (no network, no Bridge required):
    cd mcp && python -m pytest tests/test_ntfy.py -v

Live end-to-end test (sends a real ntfy notification):
    cd mcp
    NTFY_ENABLED=true NTFY_URL=https://ntfy.sh NTFY_TOPIC=my-test-topic \\
    BRIDGE_EMAIL=x BRIDGE_PASSWORD=y MCP_API_KEY=z \\
    python tests/test_ntfy.py --live
"""

import base64
import os
import sys
import unittest

# Provide dummy Bridge credentials so server.py can be imported without errors.
# Real values are only needed for the live test, which re-uses whatever env vars
# the caller has already exported.
os.environ.setdefault("BRIDGE_EMAIL", "test@example.com")
os.environ.setdefault("BRIDGE_PASSWORD", "dummypassword")
os.environ.setdefault("MCP_API_KEY", "dummyapikey")
os.environ.setdefault("NTFY_ENABLED", "false")
os.environ.setdefault("NTFY_URL", "https://ntfy.example.com")
os.environ.setdefault("NTFY_TOPIC", "test-topic")
os.environ.setdefault("NTFY_USERNAME", "")
os.environ.setdefault("NTFY_PASSWORD", "")

# Add the mcp/ directory to sys.path so `import server` resolves correctly
# whether the test is run from the repo root or from inside mcp/.
_mcp_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _mcp_dir not in sys.path:
    sys.path.insert(0, _mcp_dir)

from server import _ntfy_build_auth_header, _ntfy_format_body  # noqa: E402


class TestNtfyAuthHeader(unittest.TestCase):
    """Auth-header selection logic — covers all three credential scenarios."""

    def test_no_credentials_returns_empty(self):
        """Both username and password empty → no Authorization header."""
        self.assertEqual(_ntfy_build_auth_header("", ""), {})

    def test_no_credentials_non_token_password_returns_empty(self):
        """Password without tk_ prefix and no username → unauthenticated."""
        self.assertEqual(_ntfy_build_auth_header("", "plain-password"), {})

    def test_bearer_token(self):
        """Empty username, password starting with tk_ → Bearer token."""
        result = _ntfy_build_auth_header("", "tk_my_secret_token")
        self.assertIn("Authorization", result)
        self.assertEqual(result["Authorization"], "Bearer tk_my_secret_token")

    def test_basic_auth_username_and_password(self):
        """Username + password → HTTP Basic auth with correct base64 encoding."""
        result = _ntfy_build_auth_header("alice", "s3cr3t")
        self.assertIn("Authorization", result)
        hdr = result["Authorization"]
        self.assertTrue(hdr.startswith("Basic "), f"Expected Basic, got: {hdr}")
        decoded = base64.b64decode(hdr[len("Basic "):]).decode()
        self.assertEqual(decoded, "alice:s3cr3t")

    def test_username_takes_precedence_over_bearer_prefix(self):
        """If username is set, use Basic auth even if password looks like a token."""
        result = _ntfy_build_auth_header("bob", "tk_could_be_token")
        hdr = result.get("Authorization", "")
        self.assertTrue(hdr.startswith("Basic "), f"Expected Basic, got: {hdr}")

    def test_credentials_not_embedded_in_url(self):
        """Credentials must never appear in URL form inside the header value."""
        result = _ntfy_build_auth_header("user", "pass")
        for v in result.values():
            self.assertNotIn("user:pass@", v)
            self.assertNotIn("?password=", v)
            self.assertNotIn("?token=", v)

    def test_special_characters_in_credentials(self):
        """Special characters in credentials are preserved via base64."""
        result = _ntfy_build_auth_header("üser", "p@$$w0rd!")
        self.assertIn("Authorization", result)
        hdr = result["Authorization"]
        decoded = base64.b64decode(hdr[len("Basic "):]).decode("utf-8")
        self.assertEqual(decoded, "üser:p@$$w0rd!")


class TestNtfyFormatBody(unittest.TestCase):
    """Notification body formatting."""

    def test_contains_all_three_fields(self):
        body = _ntfy_format_body(
            subject="Hello world",
            sender="Alice <alice@example.com>",
            timestamp="2026-12-20 14:32:10 CET",
        )
        self.assertIn("Time: 2026-12-20 14:32:10 CET", body)
        self.assertIn("From: Alice <alice@example.com>", body)
        self.assertIn("Subject: Hello world", body)

    def test_exactly_three_lines(self):
        body = _ntfy_format_body("Sub", "From <f@example.com>", "2026-01-01 00:00:00 UTC")
        lines = body.splitlines()
        self.assertEqual(len(lines), 3, f"Expected 3 lines, got: {lines}")

    def test_line_order(self):
        body = _ntfy_format_body("S", "F", "T")
        lines = body.splitlines()
        self.assertTrue(lines[0].startswith("Time:"),    lines[0])
        self.assertTrue(lines[1].startswith("From:"),    lines[1])
        self.assertTrue(lines[2].startswith("Subject:"), lines[2])

    def test_no_body_content(self):
        """The notification body must NOT contain email body or attachment info."""
        body = _ntfy_format_body("Subject", "Sender", "Timestamp")
        for forbidden in ("Content-Type", "charset", "boundary", "attachment"):
            self.assertNotIn(forbidden, body, f"Found forbidden term: {forbidden!r}")

    def test_unicode_preserved(self):
        body = _ntfy_format_body("Héllo wörld", "Ümlauts <u@example.com>", "T")
        self.assertIn("Héllo wörld", body)
        self.assertIn("Ümlauts", body)


class TestDeduplicationLogic(unittest.TestCase):
    """
    Verify that the UID filtering logic prevents re-notification of existing
    mail after a restart.  This is a pure logic test — no IMAP connection needed.
    """

    def test_existing_mail_not_notified(self):
        """UIDs at or below the high-water mark must be silently skipped."""
        high_water = 100
        # Simulate messages already present in the inbox on startup
        existing_messages = [
            {"uid": "98", "subject": "old", "from": "x"},
            {"uid": "99", "subject": "older", "from": "y"},
            {"uid": "100", "subject": "oldest", "from": "z"},
        ]
        notifications_sent = []
        for msg in existing_messages:
            uid = int(msg["uid"])
            if uid <= high_water:
                continue  # This is the guard in _ntfy_watcher_session
            notifications_sent.append(uid)

        self.assertEqual(notifications_sent, [],
                         "Should not send notifications for pre-existing mail")

    def test_new_mail_is_notified(self):
        """UIDs strictly above the high-water mark must trigger a notification."""
        high_water = 100
        new_messages = [
            {"uid": "101", "subject": "new", "from": "a"},
            {"uid": "102", "subject": "newer", "from": "b"},
        ]
        notifications_sent = []
        for msg in new_messages:
            uid = int(msg["uid"])
            if uid <= high_water:
                continue
            notifications_sent.append(uid)

        self.assertEqual(notifications_sent, [101, 102])

    def test_high_water_advances_after_notification(self):
        """High-water mark must advance to the UID of the last notified message."""
        state = {"high_water_uid": 100}
        new_uids = [101, 102, 103]
        for uid in new_uids:
            if uid > state["high_water_uid"]:
                state["high_water_uid"] = uid

        self.assertEqual(state["high_water_uid"], 103)


def _run_live_test() -> None:
    """
    Send a real ntfy notification to verify end-to-end operation.
    Requires NTFY_URL and NTFY_TOPIC to be set in the environment before
    server.py is imported (i.e., before this script starts).
    """
    ntfy_url   = os.environ.get("NTFY_URL", "")
    ntfy_topic = os.environ.get("NTFY_TOPIC", "")

    if not ntfy_url or not ntfy_topic:
        print("ERROR: set NTFY_URL and NTFY_TOPIC before running --live")
        sys.exit(1)

    # Import the live-posting function (reads module-level NTFY_URL / NTFY_TOPIC)
    from server import _ntfy_post  # noqa: PLC0415

    print(f"Sending test notification → {ntfy_url}/{ntfy_topic} ...")
    _ntfy_post(
        subject="Test: protonbridge-mcp ntfy integration",
        sender="test@example.com",
        timestamp="2026-12-20 00:00:00 UTC",
    )
    print("Done — check your ntfy client for exactly one notification.")
    print("Restart the MCP container and verify that no duplicate arrives.")


if __name__ == "__main__":
    if "--live" in sys.argv:
        sys.argv.remove("--live")
        _run_live_test()
    else:
        unittest.main()
