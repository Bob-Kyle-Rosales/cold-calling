"""Connect a configured Gmail address, create drafts, and send confirmed previews."""

import base64
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from html import escape
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request

from providers import EMAIL, HTTP

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_MCP = "https://gmailmcp.googleapis.com/mcp/v1"
SCOPES = ("https://www.googleapis.com/auth/gmail.send", "https://www.googleapis.com/auth/gmail.settings.basic")
DRAFT_SCOPE = "https://www.googleapis.com/auth/gmail.drafts.create"
PREVIEW_SECONDS = 600
TOKENS = re.compile(r"\{\{(creator|content|game|platform|campaign)\}\}")


class GmailError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def google_json(url, *, form=None, payload=None, token=""):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = None
    if form is not None:
        data = urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    request = Request(url, headers=headers, data=data)
    with HTTP.open(request, timeout=15) as response:
        return json.load(response)


def google_create_draft(token, arguments):
    request = Request(GMAIL_MCP, headers={
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }, data=json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "create_draft", "arguments": arguments},
    }).encode())
    limit = 1_048_576
    with HTTP.open(request, timeout=15) as response:
        if response.headers.get_content_type() == "text/event-stream":
            payload = None
            event = []
            remaining = limit
            while remaining > 0:
                line = response.readline(remaining)
                if not line:
                    break
                remaining -= len(line)
                if line.startswith(b"data:"):
                    event.append(line[5:].strip())
                elif not line.strip() and event:
                    message = json.loads(b"\n".join(event))
                    if message.get("id") == 1:
                        payload = message
                        break
                    event.clear()
            else:
                raise ValueError("Oversized Gmail draft response")
            if payload is None:
                raise ValueError("Missing Gmail draft response")
        else:
            payload = json.loads(response.read(limit))
    if payload.get("error") or payload.get("id") != 1:
        raise ValueError("Gmail draft request failed")
    result = payload["result"]
    if result.get("isError"):
        raise ValueError("Gmail could not create the draft")
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    return json.loads(next(item["text"] for item in result["content"] if item.get("type") == "text"))


class SignatureHTML(HTMLParser):
    tags = {"a", "b", "br", "div", "em", "font", "i", "img", "p", "span", "strong", "table", "tbody", "td", "tr", "u"}
    attributes = {"alt", "align", "border", "cellpadding", "cellspacing", "color", "height", "href",
                  "size", "src", "style", "title", "width"}

    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.html = []
        self.plain = []
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag not in self.tags:
            return
        safe = []
        for name, value in attrs:
            if name not in self.attributes or not value:
                continue
            if name in {"src", "href"}:
                try:
                    url = urlsplit(value)
                    accepted = url.scheme == "https" and url.hostname and not (url.username or url.password)
                except ValueError:
                    continue
                if not accepted and not (name == "href" and value.lower().startswith("mailto:")):
                    continue
            if name == "style" and ("url" in value.lower() or "@" in value or "\\" in value):
                continue
            safe.append(f' {name}="{escape(value, quote=True)}"')
        self.html.append(f"<{tag}{''.join(safe)}>")
        if tag == "br":
            self.plain.append("\n")

    def handle_endtag(self, tag):
        if tag in self.tags and tag not in {"br", "img"}:
            self.html.append(f"</{tag}>")
        if tag in {"p", "div", "tr"}:
            self.plain.append("\n")

    def handle_data(self, text):
        self.html.append(escape(text))
        self.plain.append(text)


def format_body(body):
    inline = re.compile(r"(\*\*[^*]+\*\*|https?://[^\s<>]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,})")

    def formatted(line):
        parts = []
        for value in inline.split(line):
            text = escape(value)
            if value.startswith("**") and value.endswith("**") and len(value) > 4:
                parts.append("<strong>" + escape(value[2:-2]) + "</strong>")
            elif value.startswith(("https://", "http://")):
                parts.append(f'<a href="{text}">{text}</a>')
            elif EMAIL.fullmatch(value):
                parts.append(f'<a href="mailto:{text}">{text}</a>')
            else:
                parts.append(text)
        return "".join(parts)

    parts = []
    paragraph = []
    bullets = []
    for line in [*body.splitlines(), ""]:
        if line.startswith("- "):
            if paragraph:
                parts.append("<p>" + "<br>".join(paragraph) + "</p>")
                paragraph = []
            bullets.append("<li>" + formatted(line[2:]) + "</li>")
        else:
            if bullets:
                parts.append("<ul>" + "".join(bullets) + "</ul>")
                bullets = []
            if line.strip():
                paragraph.append(formatted(line))
            elif paragraph:
                parts.append("<p>" + "<br>".join(paragraph) + "</p>")
                paragraph = []
    return "".join(parts)


class GmailOutreach:
    def __init__(self, path):
        self.path = path
        self.client_id = os.getenv("GMAIL_CLIENT_ID", "").strip()
        self.client_secret = os.getenv("GMAIL_CLIENT_SECRET", "").strip()
        self.sender = os.getenv("GMAIL_SENDER", "").strip().lower()
        self.redirect_uri = os.getenv("GMAIL_REDIRECT_URI", "http://localhost:8081/api/gmail/callback").strip()
        parsed = urlsplit(self.redirect_uri)
        self.configured = bool(self.client_id and self.client_secret and EMAIL.fullmatch(self.sender) and
                               parsed.scheme == "http" and parsed.netloc and
                               parsed.hostname in {"localhost", "127.0.0.1"} and parsed.path == "/api/gmail/callback" and
                               not (parsed.username or parsed.password or parsed.query or parsed.fragment))
        self.lock = threading.Lock()
        self.oauth_states = {}
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""
                CREATE TABLE IF NOT EXISTS gmail_connection (
                    sender TEXT NOT NULL, client_id TEXT NOT NULL, token TEXT NOT NULL,
                    draft_access INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(sender, client_id)
                )
            """)
            if "draft_access" not in {row[1] for row in db.execute("PRAGMA table_info(gmail_connection)")}:
                db.execute("ALTER TABLE gmail_connection ADD COLUMN draft_access INTEGER NOT NULL DEFAULT 0")
            db.execute("""
                CREATE TABLE IF NOT EXISTS gmail_previews (
                    id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, creator_id TEXT NOT NULL,
                    is_test INTEGER NOT NULL, expires_at REAL NOT NULL, details TEXT NOT NULL,
                    status TEXT NOT NULL, message_id TEXT
                )
            """)
            db.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS gmail_send_once
                ON gmail_previews(campaign_id, creator_id)
                WHERE is_test = 0 AND status IN ('sending', 'sent', 'uncertain')
            """)

    def connection(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT token, draft_access FROM gmail_connection WHERE sender = ? AND client_id = ?",
                              (self.sender, self.client_id)).fetchone() or ("", 0)

    def refresh_token(self):
        return self.connection()[0]

    def status(self):
        token, draft_access = self.connection() if self.configured else ("", 0)
        return {"configured": self.configured, "connected": bool(token), "draftAccess": bool(token and draft_access),
                "sender": self.sender, "redirectUri": self.redirect_uri}

    def connect_url(self, host):
        if not self.configured:
            raise GmailError("Configure Gmail OAuth in Creator Finder first.")
        if urlsplit(self.redirect_uri).netloc.lower() != host.lower():
            raise GmailError("Open Creator Finder at the address shown in Gmail settings before connecting.")
        state, browser_key = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.lock:
            self.oauth_states = {key: entry for key, entry in self.oauth_states.items() if entry[1] > time.monotonic()}
            if len(self.oauth_states) >= 32:
                raise GmailError("Too many Gmail connection attempts. Try again in a few minutes.", 429)
            self.oauth_states[state] = (browser_key, time.monotonic() + PREVIEW_SECONDS)
        params = {
            "client_id": self.client_id, "redirect_uri": self.redirect_uri, "response_type": "code",
            "scope": " ".join((*SCOPES, DRAFT_SCOPE)), "access_type": "offline", "prompt": "consent select_account",
            "login_hint": self.sender, "state": state,
        }
        return "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params), browser_key

    def exchange(self, **fields):
        return google_json("https://oauth2.googleapis.com/token", form={
            "client_id": self.client_id, "client_secret": self.client_secret, **fields,
        })

    def identity(self, token):
        alias = google_json(GMAIL + "/settings/sendAs/" + quote(self.sender, safe=""), token=token)
        if alias.get("sendAsEmail", "").lower() != self.sender or not (
            alias.get("isPrimary") or alias.get("verificationStatus") == "accepted"
        ):
            raise GmailError("The connected Gmail account cannot send from the configured address.")
        return alias

    def finish_connect(self, state, code, browser_key):
        with self.lock:
            pending = self.oauth_states.pop(state, None)
        if not pending or pending[1] <= time.monotonic() or not secrets.compare_digest(pending[0], browser_key) or not code:
            raise GmailError("The Gmail sign-in expired or was cancelled.")
        result = self.exchange(code=code, redirect_uri=self.redirect_uri, grant_type="authorization_code")
        granted = set(result.get("scope", "").split())
        if not set(SCOPES).issubset(granted) or not result.get("refresh_token"):
            raise GmailError("Gmail did not grant both sending and signature permissions.")
        self.identity(result["access_token"])
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO gmail_connection (sender, client_id, token, draft_access) VALUES (?, ?, ?, ?)",
                       (self.sender, self.client_id, result["refresh_token"], int(DRAFT_SCOPE in granted)))
            db.execute("DELETE FROM gmail_previews WHERE status = 'ready'")

    def access_token(self):
        if not self.configured or not (refresh := self.refresh_token()):
            raise GmailError("Connect Gmail before preparing an email.")
        try:
            return self.exchange(refresh_token=refresh, grant_type="refresh_token")["access_token"]
        except (URLError, OSError, ValueError, KeyError):
            raise GmailError("Could not authorize Gmail. Open Gmail settings and reconnect.", 502) from None

    def message_content(self, campaign, creator, to, game, personal_note=""):
        if not isinstance(game, str) or len(game.strip()) > 100:
            raise GmailError("Choose a valid game.")
        if not isinstance(to, str) or len(to) > 254 or not EMAIL.fullmatch(to):
            raise GmailError("Save a valid business email for this creator first.")
        if not isinstance(personal_note, str) or len(personal_note) > 300:
            raise GmailError("Keep the personal note to 300 characters or fewer.")
        personal_note = " ".join(personal_note.splitlines()).strip()
        templates = campaign["templates"]
        values = {"creator": creator["name"], "platform": creator["platform"], "campaign": campaign["name"],
                  "game": game.strip(), "content": game.strip()}
        if not values["game"] and any(key in templates["subject"] + templates["email"] for key in ("{{game}}", "{{content}}")):
            raise GmailError("Enter the game before previewing this email.")
        subject = " ".join(TOKENS.sub(lambda match: values[match[1]], templates["subject"]).splitlines()).strip()
        body = TOKENS.sub(lambda match: values[match[1]], templates["email"]).strip()
        if not (subject and body):
            raise GmailError("Set an email subject and body in Campaigns first.")
        if personal_note:
            body = body.replace("\r\n", "\n").replace("\r", "\n")
            boundary = re.search(r"\n[\t ]*\n", body)
            position = boundary.start() if boundary else len(body)
            body = body[:position] + "\n\n" + personal_note + body[position:]
        return subject, body

    def create_draft(self, campaign, creator, recipient, game, personal_note=""):
        if not self.status()["draftAccess"]:
            raise GmailError("Reconnect in Gmail settings and allow draft creation.")
        subject, body = self.message_content(campaign, creator, recipient, game, personal_note)
        token = self.access_token()
        try:
            alias = self.identity(token)
        except (URLError, OSError, ValueError, KeyError):
            raise GmailError("Could not check the default Gmail sender. Open Gmail settings and reconnect.", 502) from None
        if not alias.get("isDefault"):
            raise GmailError("Set the configured address as your default Gmail sender to use prefilled drafts.")
        signature = SignatureHTML(str(alias.get("signature") or ""))
        if not "".join(signature.plain).strip() and "<img " not in "".join(signature.html):
            raise GmailError("Set a default signature for new messages in Gmail first.")
        plain = re.sub(r"\*\*([^*]+)\*\*", r"\1", body)
        try:
            result = google_create_draft(token, {
                "to": [recipient], "subject": subject,
                "body": plain, "htmlBody": format_body(body), "includeSignature": True,
            })
            url = result["viewUrl"]
            view = urlsplit(url)
            if view.scheme != "https" or view.netloc.lower() != "mail.google.com" or not view.path.startswith("/mail/"):
                raise ValueError("Invalid Gmail draft link")
        except HTTPError as error:
            if error.code in {401, 403}:
                raise GmailError("Gmail denied draft access. Reconnect Gmail and check your Google Workspace access.", 502) from None
            raise GmailError("Gmail did not confirm the draft. Check Gmail Drafts before trying again.", 502) from None
        except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
            raise GmailError("Gmail did not return a usable draft link. Check Gmail Drafts before trying again.", 502) from None
        return {"url": url}

    def preview(self, campaign, creator_id, creator, recipient, game, test=False, *, personal_note=""):
        if type(test) is not bool:
            raise GmailError("Choose a valid game and test setting.")
        to = self.sender if test else recipient
        subject, body = self.message_content(campaign, creator, to, game, personal_note)
        token = self.access_token()
        try:
            alias = self.identity(token)
        except (URLError, OSError, ValueError, KeyError):
            raise GmailError("Could not read the saved Gmail signature. Check the connected account.", 502) from None
        signature = SignatureHTML(str(alias.get("signature") or ""))
        footer = "".join(signature.html).strip()
        signature_text = "".join(signature.plain).strip()
        if not signature_text and "<img " not in footer:
            raise GmailError("Set a signature for the configured address in Gmail before sending.")
        html = format_body(body) + '<div class="gmail_signature">' + footer + "</div>"
        plain = re.sub(r"\*\*([^*]+)\*\*", r"\1", body) + "\n\n" + signature_text
        preview_id = secrets.token_urlsafe(32)
        display_name = " ".join(str(alias.get("displayName") or "").splitlines())
        details = {"to": to, "subject": subject, "html": html, "plain": plain, "creator": creator,
                   "sender": self.sender, "displayName": display_name}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM gmail_previews WHERE status IN ('ready', 'failed') AND expires_at <= ?", (time.time(),))
            db.execute("INSERT INTO gmail_previews VALUES (?, ?, ?, ?, ?, ?, 'ready', NULL)",
                       (preview_id, campaign["id"], creator_id, test, time.time() + PREVIEW_SECONDS, json.dumps(details)))
        return {"id": preview_id, "from": self.sender, "to": to, "subject": subject, "html": html, "test": test}

    def send(self, preview_id):
        if not isinstance(preview_id, str) or not re.fullmatch(r"[\w-]{43}", preview_id):
            raise GmailError("Open a fresh Gmail preview first.")
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("""
                SELECT campaign_id, creator_id, is_test, expires_at, details, status, message_id
                FROM gmail_previews WHERE id = ?
            """, (preview_id,)).fetchone()
        if not row:
            raise GmailError("Open a fresh Gmail preview first.")
        campaign, creator_id, test, expires_at, payload, status, message_id = row
        if status == "sent":
            return {"messageId": message_id, "test": bool(test)}
        if status != "ready" or expires_at <= time.time():
            raise GmailError("This preview can no longer be sent. If you already clicked Send, check Gmail Sent first.", 409)
        details = json.loads(payload)
        if details["sender"] != self.sender:
            raise GmailError("The Gmail sender changed. Open a fresh preview.")
        token = self.access_token()
        message = EmailMessage()
        message["From"] = Address(display_name=details.get("displayName", ""), addr_spec=self.sender)
        message["To"] = details["to"]
        message["Subject"] = details["subject"]
        message.set_content(details["plain"])
        message.add_alternative(details["html"], subtype="html")
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if not test and db.execute(
                    "SELECT 1 FROM campaign_outreach WHERE campaign_id = ? AND creator_id = ? AND channel = 'email'",
                    (campaign, creator_id),
                ).fetchone():
                    raise GmailError("This creator is already marked as emailed for this campaign.", 409)
                changed = db.execute("UPDATE gmail_previews SET status = 'sending' WHERE id = ? AND status = 'ready' AND expires_at > ?",
                                     (preview_id, time.time()))
                if changed.rowcount != 1:
                    raise GmailError("This preview is already being sent or has expired.", 409)
        except sqlite3.IntegrityError:
            raise GmailError("An email for this creator and campaign was already attempted. Check Gmail Sent.", 409) from None
        try:
            result = google_json(GMAIL + "/messages/send", payload={"raw": raw}, token=token)
            message_id = result["id"]
            if not isinstance(message_id, str) or not message_id:
                raise ValueError("Missing message ID")
        except HTTPError as error:
            if error.code in {400, 401, 403, 404, 429}:
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute("UPDATE gmail_previews SET status = 'failed' WHERE id = ?", (preview_id,))
                raise GmailError(f"Gmail rejected the email (HTTP {error.code}). Check Gmail settings and open a fresh preview.", 502) from None
            self.record_uncertain(preview_id)
            raise GmailError("Gmail did not confirm the send. Check Gmail Sent before trying again.", 502) from None
        except (URLError, OSError, ValueError, KeyError):
            self.record_uncertain(preview_id)
            raise GmailError("Gmail did not confirm the send. Check Gmail Sent before trying again.", 502) from None
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("UPDATE gmail_previews SET status = 'sent', message_id = ?, details = '{}' WHERE id = ?",
                           (message_id, preview_id))
                if not test:
                    db.execute("INSERT INTO campaign_outreach VALUES (?, ?, 'email', ?) ON CONFLICT DO NOTHING",
                               (campaign, creator_id, datetime.now(timezone.utc).isoformat()))
                    db.execute("""
                        INSERT INTO outreach_creators (creator_id, snapshot) VALUES (?, ?)
                        ON CONFLICT(creator_id) DO UPDATE SET snapshot = excluded.snapshot
                    """, (creator_id, json.dumps(details["creator"])))
        except sqlite3.Error:
            raise GmailError("Gmail accepted the email, but Creator Finder could not save the sent mark. Check Gmail Sent.", 503) from None
        return {"messageId": message_id, "test": bool(test)}

    def record_uncertain(self, preview_id):
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("UPDATE gmail_previews SET status = 'uncertain', details = '{}' WHERE id = ?", (preview_id,))
        except sqlite3.Error:
            # The durable 'sending' claim still prevents another send.
            pass
