#!/usr/bin/env python3
"""
Proton Bridge MCP Server (MCP SDK v2)
Exposes ProtonMail as MCP tools via the local Bridge IMAP/SMTP.
Runs as HTTP/SSE with Bearer-token auth, LAN-bound via Docker port mapping.
"""

import asyncio
import email as email_lib
import hmac
import imaplib
import json
import logging
import os
import re
import smtplib
import ssl
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from email.header import decode_header, make_header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import getaddresses

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.sse import TransportSecuritySettings
from starlette.responses import PlainTextResponse

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("protonmcp")

# ── Config ──────────────────────────────────────────────────────────────────

_required = {"BRIDGE_EMAIL", "BRIDGE_PASSWORD", "MCP_API_KEY"}
_missing = _required - set(os.environ)
if _missing:
    log.error("Missing required environment variables: %s", ", ".join(sorted(_missing)))
    log.error("Copy .env.example to .env, fill in the values, and restart.")
    raise SystemExit(1)

IMAP_HOST    = os.environ.get("IMAP_HOST", "bridge")
IMAP_PORT    = int(os.environ.get("IMAP_PORT", "12143"))
SMTP_HOST    = os.environ.get("SMTP_HOST", "bridge")
SMTP_PORT    = int(os.environ.get("SMTP_PORT", "12025"))
BRIDGE_SSL   = os.environ.get("BRIDGE_SSL", "false").lower() == "true"
BRIDGE_EMAIL = os.environ["BRIDGE_EMAIL"]
BRIDGE_PASS  = os.environ["BRIDGE_PASSWORD"]
API_KEY      = os.environ["MCP_API_KEY"]
MCP_PORT_NUM = int(os.environ.get("MCP_PORT", "3000"))

# Self-signed cert from Bridge — skip verification within the Docker network
_ssl_ctx = ssl.create_default_context()
_ssl_ctx.check_hostname = False
_ssl_ctx.verify_mode = ssl.CERT_NONE

# ── ntfy: configuration ───────────────────────────────────────────────────────

NTFY_ENABLED    = os.environ.get("NTFY_ENABLED", "false").lower() == "true"
NTFY_URL        = os.environ.get("NTFY_URL", "").rstrip("/")
NTFY_TOPIC      = os.environ.get("NTFY_TOPIC", "")
NTFY_USERNAME   = os.environ.get("NTFY_USERNAME", "")
NTFY_PASSWORD   = os.environ.get("NTFY_PASSWORD", "")
NTFY_STATE_FILE = os.environ.get("NTFY_STATE_FILE", "/app/state/notify_state.json")

_ntfy_ok = True
if NTFY_ENABLED:
    if not NTFY_URL:
        log.error("ntfy: NTFY_ENABLED=true but NTFY_URL is not set — disabling watcher")
        _ntfy_ok = False
    elif not NTFY_TOPIC:
        log.error("ntfy: NTFY_ENABLED=true but NTFY_TOPIC is not set — disabling watcher")
        _ntfy_ok = False

# ── IMAP/SMTP helpers ────────────────────────────────────────────────────────

@contextmanager
def imap_conn(readonly: bool = True):
    if BRIDGE_SSL:
        c = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=_ssl_ctx)
    else:
        c = imaplib.IMAP4(IMAP_HOST, IMAP_PORT)
    c.login(BRIDGE_EMAIL, BRIDGE_PASS)
    try:
        yield c
    finally:
        try:
            c.logout()
        except Exception:
            pass


@contextmanager
def smtp_conn():
    if BRIDGE_SSL:
        c = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=_ssl_ctx)
    else:
        c = smtplib.SMTP(SMTP_HOST, SMTP_PORT)
        # Attempt STARTTLS if the server advertises it; ignore if not supported
        try:
            c.starttls(context=_ssl_ctx)
        except smtplib.SMTPNotSupportedError:
            pass
    c.login(BRIDGE_EMAIL, BRIDGE_PASS)
    try:
        yield c
    finally:
        try:
            c.quit()
        except Exception:
            pass


def _decode_hdr(h) -> str:
    if not h:
        return ""
    try:
        return str(make_header(decode_header(str(h))))
    except Exception:
        return str(h)


def _quote_imap(value: str) -> str:
    """Quote an IMAP string argument, escaping backslashes and double quotes."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _validate_uid(uid: str) -> str:
    """Reject anything that is not a single numeric UID.

    Without this, a value like ``1:*`` or ``1,2,3`` is a valid IMAP sequence
    set and would operate on many messages (e.g. delete the whole folder).
    """
    if not re.fullmatch(r"\d+", str(uid)):
        raise ValueError(f"Invalid UID: {uid!r} (expected a single numeric UID)")
    return str(uid)


def _validate_folder(folder: str) -> str:
    """Reject folder names containing CR/LF (IMAP command injection)."""
    if "\r" in folder or "\n" in folder:
        raise ValueError("Invalid folder name: control characters are not allowed")
    return folder


def _select(c: imaplib.IMAP4, folder: str, readonly: bool = True):
    _validate_folder(folder)
    return c.select(_quote_imap(folder), readonly=readonly)


def _fetch_headers(c: imaplib.IMAP4, uids: list[bytes]) -> list[dict]:
    if not uids:
        return []
    uid_str = b",".join(uids)
    ok, msgs = c.uid("fetch", uid_str, "(UID FLAGS RFC822.HEADER)")
    if ok != "OK":
        return []
    result = []
    for item in msgs:
        if not isinstance(item, tuple):
            continue
        try:
            meta = item[0].decode("utf-8", errors="replace")
            raw = item[1]
            uid_m = re.search(r"UID (\d+)", meta)
            uid = uid_m.group(1) if uid_m else "?"
            seen = "\\Seen" in meta
            msg = email_lib.message_from_bytes(raw)
            result.append({
                "uid": uid,
                "subject": _decode_hdr(msg["Subject"]),
                "from": _decode_hdr(msg["From"]),
                "to": _decode_hdr(msg["To"]),
                "date": msg["Date"] or "",
                "seen": seen,
            })
        except Exception as exc:
            log.warning("header parse error: %s", exc)
    return result


# ── Tool implementations (sync, run via run_in_executor) ─────────────────────

def _list_folders() -> list[str]:
    with imap_conn() as c:
        _, data = c.list()
        folders = []
        for item in data or []:
            if isinstance(item, bytes):
                item = item.decode("utf-8", errors="replace")
            m = (re.search(r'"/" "(.+)"$', item)
              or re.search(r'"/" (.+)$', item))
            if m:
                folders.append(m.group(1).strip().strip('"'))
        return folders


def _list_messages(folder: str, limit: int, unread_only: bool) -> list[dict]:
    limit = max(1, min(limit, 100))
    with imap_conn(readonly=True) as c:
        _select(c, folder)
        ok, data = c.uid("search", None, "UNSEEN" if unread_only else "ALL")
        if ok != "OK" or not data[0]:
            return []
        uids = list(reversed(data[0].split()))[:limit]
        return _fetch_headers(c, uids)


def _get_message(uid: str, folder: str) -> dict:
    uid = _validate_uid(uid)
    with imap_conn(readonly=True) as c:
        _select(c, folder)
        ok, data = c.uid("fetch", uid.encode(), "(RFC822)")
        if ok != "OK" or not data or not isinstance(data[0], tuple):
            return {"error": "Message not found"}
        msg = email_lib.message_from_bytes(data[0][1])
        body_plain = body_html = ""
        attachments = []
        if msg.is_multipart():
            for part in msg.walk():
                ct = part.get_content_type()
                disp = str(part.get("Content-Disposition", ""))
                fname = part.get_filename()
                if fname or "attachment" in disp:
                    attachments.append(_decode_hdr(fname) or "unnamed")
                elif ct == "text/plain" and not body_plain:
                    pl = part.get_payload(decode=True)
                    if pl:
                        body_plain = pl.decode(part.get_content_charset("utf-8") or "utf-8", errors="replace")
                elif ct == "text/html" and not body_html:
                    pl = part.get_payload(decode=True)
                    if pl:
                        body_html = pl.decode(part.get_content_charset("utf-8") or "utf-8", errors="replace")
        else:
            pl = msg.get_payload(decode=True)
            if pl:
                body_plain = pl.decode(msg.get_content_charset("utf-8") or "utf-8", errors="replace")
        return {
            "uid": uid,
            "subject": _decode_hdr(msg["Subject"]),
            "from": _decode_hdr(msg["From"]),
            "to": _decode_hdr(msg["To"]),
            "cc": _decode_hdr(msg["Cc"]),
            "date": msg["Date"] or "",
            "body": body_plain or body_html,
            "content_type": "text/plain" if body_plain else "text/html",
            "attachments": attachments,
        }


def _search_messages(query: str, folder: str, field: str, limit: int) -> list[dict]:
    field = field.upper()
    if field not in ("TEXT", "FROM", "SUBJECT", "TO", "BODY"):
        field = "TEXT"
    limit = max(1, min(limit, 50))
    with imap_conn(readonly=True) as c:
        _select(c, folder)
        try:
            ok, data = c.uid("search", "CHARSET", "UTF-8", field, query)
            if ok != "OK":
                raise RuntimeError()
        except Exception:
            ok, data = c.uid("search", None, field, query)
        if ok != "OK" or not data[0]:
            return []
        uids = list(reversed(data[0].split()))[:limit]
        return _fetch_headers(c, uids)


def _validate_header(value: str, name: str) -> str:
    """Reject CR/LF in a header value (header injection)."""
    if "\r" in value or "\n" in value:
        raise ValueError(f"Invalid {name}: control characters are not allowed")
    return value


def _send_message(to: str, subject: str, body: str, cc: str, bcc: str) -> str:
    for name, value in (("to", to), ("subject", subject), ("cc", cc), ("bcc", bcc)):
        _validate_header(value, name)
    msg = MIMEMultipart("alternative")
    msg["From"] = BRIDGE_EMAIL
    msg["To"] = to
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = cc
    if bcc:
        msg["Bcc"] = bcc
    msg.attach(MIMEText(body, "plain", "utf-8"))
    all_rcpt = [addr for _, addr in getaddresses([a for a in [to, cc, bcc] if a]) if addr]
    with smtp_conn() as s:
        s.sendmail(BRIDGE_EMAIL, all_rcpt, msg.as_string())
    return f"Sent to {to}"


def _move_message(uid: str, source: str, dest: str) -> str:
    uid = _validate_uid(uid)
    _validate_folder(dest)
    with imap_conn(readonly=False) as c:
        _select(c, source, readonly=False)
        ok, _ = c.uid("copy", uid.encode(), _quote_imap(dest))
        if ok != "OK":
            return f"Failed to copy to {dest}"
        ok, _ = c.uid("store", uid.encode(), "+FLAGS", "\\Deleted")
        if ok != "OK":
            return f"Copied to {dest} but failed to mark {uid} deleted"
        c.expunge()
    return f"Moved {uid} from {source} to {dest}"


def _delete_message(uid: str, folder: str) -> str:
    uid = _validate_uid(uid)
    with imap_conn(readonly=False) as c:
        ok, folder_list = c.list()
        trash = "Trash"
        for item in folder_list or []:
            if isinstance(item, bytes):
                item = item.decode("utf-8", errors="replace")
            if re.search(r"\\Trash", item, re.IGNORECASE):
                m = re.search(r'"/" "?([^"]+)"?\s*$', item)
                if m:
                    trash = m.group(1).strip().strip('"')
                    break
        _select(c, folder, readonly=False)
        if folder.lower() not in (trash.lower(), "trash"):
            ok, _ = c.uid("copy", uid.encode(), _quote_imap(trash))
            if ok != "OK":
                return f"Failed to copy {uid} to {trash} — message not deleted"
        ok, _ = c.uid("store", uid.encode(), "+FLAGS", "\\Deleted")
        if ok != "OK":
            return f"Failed to mark {uid} deleted — message not deleted"
        c.expunge()
    return f"Deleted {uid} (moved to {trash})"


def _mark_message(uid: str, folder: str, read: bool) -> str:
    uid = _validate_uid(uid)
    with imap_conn(readonly=False) as c:
        _select(c, folder, readonly=False)
        ok, _ = c.uid("store", uid.encode(), "+FLAGS" if read else "-FLAGS", "\\Seen")
        if ok != "OK":
            return f"Failed to mark {uid} as {'read' if read else 'unread'}"
    return f"Marked {uid} as {'read' if read else 'unread'}"


# ── ntfy: HTTP publishing ─────────────────────────────────────────────────────

def _ntfy_build_auth_header(username: str, password: str) -> dict:
    """
    Return the Authorization header dict for ntfy.

    Priority:
      - username set                     → HTTP Basic auth
      - username empty, password ∈ tk_*  → Bearer token
      - both empty                        → no auth header (unauthenticated)
    Credentials are never embedded in the URL.
    """
    if username:
        import base64
        b64 = base64.b64encode(f"{username}:{password}".encode()).decode()
        return {"Authorization": f"Basic {b64}"}
    if password.startswith("tk_"):
        return {"Authorization": f"Bearer {password}"}
    return {}


def _ntfy_auth_headers() -> dict:
    return _ntfy_build_auth_header(NTFY_USERNAME, NTFY_PASSWORD)


def _ntfy_sanitize(value: str) -> str:
    """Collapse CR/LF so a header value cannot break the three-line body or inject headers."""
    return str(value).replace("\r", " ").replace("\n", " ")


def _ntfy_format_body(subject: str, sender: str, timestamp: str) -> str:
    """Return the plain-text ntfy notification body (exactly three lines)."""
    return (
        f"Time: {_ntfy_sanitize(timestamp)}\n"
        f"From: {_ntfy_sanitize(sender)}\n"
        f"Subject: {_ntfy_sanitize(subject)}"
    )


def _ntfy_post(subject: str, sender: str, timestamp: str) -> None:
    """
    POST a new-mail notification to ntfy.
    Non-fatal: logs a warning on failure and returns normally.
    """
    from urllib.error import URLError
    from urllib.request import Request, urlopen

    body = _ntfy_format_body(subject, sender, timestamp)
    url = f"{NTFY_URL}/{NTFY_TOPIC}"

    headers = {
        "Content-Type": "text/plain; charset=utf-8",
        "Title": f"New email: {_ntfy_sanitize(subject)[:60]}",
    }
    headers.update(_ntfy_auth_headers())

    req = Request(url, data=body.encode("utf-8"), headers=headers, method="POST")
    try:
        with urlopen(req, timeout=5) as resp:
            if resp.status not in (200, 201, 202):
                log.warning("ntfy: unexpected HTTP %d from server", resp.status)
            else:
                log.info("ntfy: notification sent — %r", subject[:60])
    except URLError as exc:
        log.warning("ntfy: HTTP error posting notification: %s", exc)
    except Exception as exc:
        log.warning("ntfy: unexpected error posting notification: %s", exc)


# ── ntfy: state persistence ───────────────────────────────────────────────────

def _load_ntfy_state() -> dict:
    """Load persisted watcher state; returns {} on missing, corrupt or non-dict file."""
    try:
        with open(NTFY_STATE_FILE) as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_ntfy_state(state: dict) -> None:
    """Atomically write watcher state to disk. Non-fatal on failure."""
    try:
        parent = os.path.dirname(NTFY_STATE_FILE)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = NTFY_STATE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.replace(tmp, NTFY_STATE_FILE)
    except Exception as exc:
        log.warning("ntfy: could not save state: %s", exc)


# ── ntfy: IMAP IDLE watcher ───────────────────────────────────────────────────

_IDLE_REFRESH  = 25 * 60  # re-send IDLE every 25 min (server timeouts ~30 min)
_POLL_INTERVAL = 60        # fallback poll interval in seconds


def _imap_watcher_conn() -> imaplib.IMAP4:
    """Return a fresh authenticated IMAP connection (no mailbox selected yet)."""
    if BRIDGE_SSL:
        c = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=_ssl_ctx)
    else:
        c = imaplib.IMAP4(IMAP_HOST, IMAP_PORT)
    c.login(BRIDGE_EMAIL, BRIDGE_PASS)
    return c


def _imap_inbox_baseline(c: imaplib.IMAP4) -> tuple[str, int]:
    """
    SELECT INBOX on *c* and return (uidvalidity_str, max_uid_int).
    max_uid is 0 when the inbox is empty.
    """
    c.select("INBOX", readonly=True)

    uidvalidity = "0"
    for item in c.untagged_responses.get("OK", []):
        if isinstance(item, bytes):
            m = re.search(rb"\[UIDVALIDITY (\d+)\]", item)
            if m:
                uidvalidity = m.group(1).decode()
                break

    ok, data = c.uid("search", None, "ALL")
    max_uid = 0
    if ok == "OK" and data and data[0]:
        uids = [int(u) for u in data[0].split() if u]
        if uids:
            max_uid = max(uids)

    return uidvalidity, max_uid


def _imap_do_idle(c: imaplib.IMAP4, timeout_secs: float) -> bool:
    """
    Execute IMAP IDLE for up to *timeout_secs* seconds.

    Returns True  if the server sent an EXISTS or RECENT response (new mail).
    Returns False on a clean timeout (caller should re-enter IDLE).
    Returns False immediately if the server does not support IDLE.
    Raises ConnectionError / OSError on hard socket errors (triggers reconnect).

    Implementation note: uses imaplib internals (_new_tag, send, readline, sock)
    that are stable in CPython 3.x and commonly used for IDLE support.
    """
    tag = c._new_tag()
    c.send(tag + b" IDLE\r\n")

    # Read continuation response — server should reply "+ idling"
    cont = c.readline()
    if not cont.startswith(b"+"):
        # IDLE not accepted. Drain the tagged response so it is not misread as
        # the reply to the next command, then tell the caller to fall back to
        # polling.
        _drain_until_tag(c, tag)
        c.tagged_commands.pop(tag, None)
        return False

    old_timeout = c.sock.gettimeout()
    new_mail = False

    try:
        c.sock.settimeout(timeout_secs)
        while True:
            try:
                line = c.readline()
                if not line:
                    raise ConnectionError("IMAP connection closed during IDLE")
                if b"EXISTS" in line or b"RECENT" in line:
                    new_mail = True
                    break
                if b"BYE" in line:
                    raise ConnectionError("Server sent BYE during IDLE")
                # Other untagged responses (FLAGS, etc.) — ignore and keep waiting
            except TimeoutError:
                break  # Normal timeout — exit IDLE to re-send it
    finally:
        c.sock.settimeout(old_timeout)
        # Send DONE to exit IDLE mode
        try:
            c.send(b"DONE\r\n")
        except OSError:
            c.tagged_commands.pop(tag, None)
            raise

        # Drain responses until we see the IDLE tag completion line
        _drain_until_tag(c, tag)

        # Remove from tagged_commands so imaplib stays internally consistent
        c.tagged_commands.pop(tag, None)
        try:
            c.sock.settimeout(old_timeout)
        except Exception:
            pass

    return new_mail


def _drain_until_tag(c: imaplib.IMAP4, tag: bytes, timeout_secs: float = 10) -> None:
    """Read lines until the tagged completion line for *tag* is seen.

    Bounded by a deadline rather than a fixed line count, so a chatty server
    cannot leave the tagged response unread.
    """
    deadline = time.monotonic() + timeout_secs
    try:
        c.sock.settimeout(timeout_secs)
        while time.monotonic() < deadline:
            resp = c.readline()
            if not resp:
                break
            if resp.startswith(tag + b" "):
                break
    except Exception:
        pass


def _fetch_new_messages_since(min_uid: int) -> list[dict]:
    """
    Return header dicts for INBOX messages with UID > min_uid.
    Opens a fresh connection; safe to call while the IDLE connection is active.
    """
    with imap_conn(readonly=True) as c:
        _select(c, "INBOX")
        ok, data = c.uid("search", None, f"UID {min_uid + 1}:*")
        if ok != "OK" or not data or not data[0]:
            return []
        raw_uids = data[0].split()
        new_uids = [u for u in raw_uids if int(u) > min_uid]
        return _fetch_headers(c, new_uids)


def _ntfy_notify_new_messages(state: dict) -> None:
    """
    Fetch INBOX messages above the high-water mark, post one ntfy notification
    per message, and advance the mark. Used both by the IDLE loop and by the
    reconnect backfill.
    """
    hw = state.get("high_water_uid", 0)
    new_msgs = _fetch_new_messages_since(hw)

    for msg in new_msgs:
        uid_str = msg.get("uid", "0")
        uid = int(uid_str) if uid_str.isdigit() else 0
        if uid <= hw:
            continue  # Deduplication guard (should not normally trigger)

        ts = datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        _ntfy_post(
            subject=msg.get("subject", "(no subject)"),
            sender=msg.get("from", "unknown"),
            timestamp=ts,
        )

        if uid > state.get("high_water_uid", 0):
            state["high_water_uid"] = uid
            _save_ntfy_state(state)


def _ntfy_watcher_session(state: dict) -> None:
    """
    Single IMAP watch session.

    1. Connects to INBOX and establishes a high-water UID baseline. A fresh
       start (no persisted state) baselines silently — no notifications for
       mail that already exists. A reconnect (persisted state present) backfills
       notifications for mail that arrived while disconnected.
    2. Loops via IMAP IDLE (or falls back to polling every _POLL_INTERVAL s if
       IDLE is not advertised).
    3. On new-mail signal, fetches headers for UIDs above the high-water mark,
       sends one ntfy notification per message, and advances the mark.
    4. Persists the high-water mark + UIDVALIDITY so a reconnect within the
       same session never double-notifies.

    Raises on hard connection errors; the caller (_ntfy_watcher_main) handles
    the retry with back-off.
    """
    c = _imap_watcher_conn()
    try:
        uidvalidity, current_max = _imap_inbox_baseline(c)

        if state.get("uidvalidity") != uidvalidity:
            # Fresh start, or the server's UIDVALIDITY changed (UIDs are no
            # longer comparable). Baseline silently.
            log.info(
                "ntfy: UIDVALIDITY changed (%s→%s); resetting baseline to UID %d",
                state.get("uidvalidity", "none"), uidvalidity, current_max,
            )
            state.update({"uidvalidity": uidvalidity, "high_water_uid": current_max})
        elif current_max > state.get("high_water_uid", 0):
            # Reconnect: mail arrived while we were disconnected. Backfill
            # notifications for it instead of silently advancing the mark.
            log.info(
                "ntfy: reconnect — backfilling UIDs %d..%d",
                state.get("high_water_uid", 0) + 1, current_max,
            )
            _ntfy_notify_new_messages(state)
        _save_ntfy_state(state)

        # Detect IDLE capability
        ok, cap_data = c.capability()
        raw_caps = ""
        if ok == "OK" and cap_data:
            raw_caps = (
                cap_data[0].decode("utf-8", errors="replace")
                if isinstance(cap_data[0], bytes) else str(cap_data[0])
            ).upper()
        has_idle = "IDLE" in raw_caps

        log.info(
            "ntfy: session ready (IDLE=%s, baseline UID=%d)",
            has_idle, state.get("high_water_uid", 0),
        )

        while True:
            if has_idle:
                new_mail = _imap_do_idle(c, _IDLE_REFRESH)
            else:
                time.sleep(_POLL_INTERVAL)
                new_mail = True  # Always check after poll interval

            if not new_mail:
                continue  # Timeout — re-enter IDLE

            _ntfy_notify_new_messages(state)

    finally:
        try:
            c.logout()
        except Exception:
            pass


def _ntfy_watcher_main() -> None:
    """
    Main loop for the ntfy watcher daemon thread.
    Retries the IMAP session forever with a 30 s back-off on errors.
    """
    state = _load_ntfy_state()
    log.info("ntfy: watcher started (persisted state: %s)", state or "none")
    while True:
        try:
            _ntfy_watcher_session(state)
        except Exception as exc:
            log.warning("ntfy: session error — %s; reconnecting in 30 s", exc)
            time.sleep(30)


# ── MCP Server (v2 / MCPServer) ───────────────────────────────────────────────

mcp = MCPServer("protonmail-bridge")


async def _run(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(None, fn, *args)


@mcp.tool()
async def list_folders() -> str:
    """List all email folders/mailboxes in ProtonMail."""
    return json.dumps(await _run(_list_folders), ensure_ascii=False)


@mcp.tool()
async def list_messages(
    folder: str = "INBOX",
    limit: int = 20,
    unread_only: bool = False,
) -> str:
    """List recent messages with metadata (uid, subject, from, date, seen). limit max 100."""
    return json.dumps(await _run(_list_messages, folder, limit, unread_only), ensure_ascii=False, indent=2)


@mcp.tool()
async def get_message(uid: str, folder: str = "INBOX") -> str:
    """Get the full content of a message by UID (from list_messages)."""
    return json.dumps(await _run(_get_message, uid, folder), ensure_ascii=False, indent=2)


@mcp.tool()
async def search_messages(
    query: str,
    folder: str = "INBOX",
    field: str = "TEXT",
    limit: int = 20,
) -> str:
    """Search messages. field: TEXT (default), FROM, SUBJECT, TO, BODY. limit max 50."""
    return json.dumps(await _run(_search_messages, query, folder, field, limit), ensure_ascii=False, indent=2)


@mcp.tool()
async def send_message(
    to: str,
    subject: str,
    body: str,
    cc: str = "",
    bcc: str = "",
) -> str:
    """Send an email via ProtonMail. to/cc/bcc accept comma-separated addresses."""
    return await _run(_send_message, to, subject, body, cc, bcc)


@mcp.tool()
async def move_message(uid: str, dest_folder: str, source_folder: str = "INBOX") -> str:
    """Move a message to another folder."""
    return await _run(_move_message, uid, source_folder, dest_folder)


@mcp.tool()
async def delete_message(uid: str, folder: str = "INBOX") -> str:
    """Delete a message (moves to Trash)."""
    return await _run(_delete_message, uid, folder)


@mcp.tool()
async def mark_message(uid: str, folder: str = "INBOX", read: bool = True) -> str:
    """Mark a message as read or unread."""
    return await _run(_mark_message, uid, folder, read)


# ── Bearer-token auth middleware ─────────────────────────────────────────────

class BearerAuth:
    """
    Pure ASGI middleware enforcing the Bearer token on every request except
    /health.

    Implemented as a raw ASGI callable rather than Starlette's
    BaseHTTPMiddleware: the latter buffers the response body and cannot wrap
    the long-lived SSE stream returned by /sse, which raised
    ``AssertionError: Unexpected message: http.response.start`` on every client
    disconnect.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if path == "/health":
            await PlainTextResponse("ok")(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        auth = headers.get(b"authorization", b"").decode("latin-1")
        if not (auth.startswith("Bearer ") and hmac.compare_digest(auth[7:], API_KEY)):
            client = scope.get("client")
            log.warning("Rejected request from %s — bad/missing token", client)
            await PlainTextResponse("Unauthorized", status_code=401)(
                scope, receive, send
            )
            return

        await self.app(scope, receive, send)


# ── Entry point ──────────────────────────────────────────────────────────────

# Allow any host — we're LAN-only via Docker port binding + bearer token auth.
# DNS rebinding protection is kept for Origin, but host validation is relaxed
# since we're binding to a LAN IP, not localhost.
_transport_security = TransportSecuritySettings(
    enable_dns_rebinding_protection=False,
)

app = mcp.sse_app(host="0.0.0.0", transport_security=_transport_security)
app.add_middleware(BearerAuth)


if __name__ == "__main__":
    if NTFY_ENABLED and _ntfy_ok:
        _ntfy_thread = threading.Thread(
            target=_ntfy_watcher_main, daemon=True, name="ntfy-watcher"
        )
        _ntfy_thread.start()
        log.info("ntfy: watcher thread launched")
    elif NTFY_ENABLED and not _ntfy_ok:
        log.warning("ntfy: watcher disabled due to invalid configuration (see errors above)")

    log.info("Proton Bridge MCP server on 0.0.0.0:%d  (SSE at /sse)", MCP_PORT_NUM)
    uvicorn.run(app, host="0.0.0.0", port=MCP_PORT_NUM, log_level="info")
