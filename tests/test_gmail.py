import base64
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from email import policy
from email.message import Message
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from gmail import DRAFT_SCOPE, GMAIL_MCP, SCOPES, GmailError, GmailOutreach, google_create_draft
from outreach import OutreachStore


class GmailTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "outreach.sqlite3"
        self.outreach = OutreachStore(path)
        self.gmail = GmailOutreach(path)
        self.gmail.sender = "medal@example.com"
        self.campaign = {
            "id": "status-ai", "name": "Example", "templates": {
                "subject": "{{creator}} x {{campaign}}", "email": "Love your **{{game}}** videos on {{platform}}!\n\n- A bullet",
            },
        }
        self.creator = {"name": "Creator", "platform": "TikTok"}
        self.creator_id = "TikTok:@creator"

    def preview(self, test=False, personal_note=""):
        with patch.object(self.gmail, "access_token", return_value="test"), patch.object(
            self.gmail, "identity", return_value={
                "signature": '<div>Charlyyy<br><img src="https://example.com/logo.png" onerror="bad()"></div>',
            },
        ):
            return self.gmail.preview(self.campaign, self.creator_id, self.creator, "creator@example.com", "Fortnite",
                                      test, personal_note=personal_note)

    def test_preview_send_and_mark_are_idempotent(self):
        note = "Your <duo> getaway in the last clip made me laugh."
        preview = self.preview(personal_note=note)
        self.assertEqual((preview["from"], preview["to"], preview["subject"]),
                         ("medal@example.com", "creator@example.com", "Creator x Example"))
        self.assertIn("<strong>Fortnite</strong>", preview["html"])
        self.assertIn("<li>A bullet</li>", preview["html"])
        self.assertIn("<p>Your &lt;duo&gt; getaway in the last clip made me laugh.</p><ul>", preview["html"])
        self.assertIn('src="https://example.com/logo.png"', preview["html"])
        self.assertNotIn("onerror", preview["html"])
        self.assertEqual(self.outreach.all("status-ai"), {})
        with patch.object(self.gmail, "access_token", return_value="test"), patch(
            "gmail.google_json", return_value={"id": "message-123"},
        ) as send:
            self.assertEqual(self.gmail.send(preview["id"]), {"messageId": "message-123", "test": False})
            self.assertEqual(self.gmail.send(preview["id"]), {"messageId": "message-123", "test": False})
            send.assert_called_once()
        raw = base64.urlsafe_b64decode(send.call_args.kwargs["payload"]["raw"])
        message = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(message["To"], "creator@example.com")
        self.assertIn(note, message.get_body(preferencelist=("plain",)).get_content())
        self.assertIn("Charlyyy", message.get_body(preferencelist=("plain",)).get_content())
        self.assertIn("logo.png", message.get_body(preferencelist=("html",)).get_content())
        self.assertIn("email", self.outreach.all("status-ai")[self.creator_id])
        self.assertEqual(self.outreach.all("droid-tycoon"), {})

    def test_test_email_uses_own_inbox_and_does_not_mark_creator(self):
        preview = self.preview(test=True)
        self.assertEqual(preview["to"], "medal@example.com")
        with patch.object(self.gmail, "access_token", return_value="test"), patch(
            "gmail.google_json", return_value={"id": "test-message"},
        ):
            self.assertTrue(self.gmail.send(preview["id"])["test"])
        self.assertEqual(self.outreach.all("status-ai"), {})

    def test_unconfirmed_send_blocks_retry_and_does_not_mark_creator(self):
        first, second = self.preview(), self.preview()
        with patch.object(self.gmail, "access_token", return_value="test"), patch(
            "gmail.google_json", side_effect=URLError("timeout"),
        ) as send:
            with self.assertRaisesRegex(GmailError, "did not confirm"):
                self.gmail.send(first["id"])
            with self.assertRaisesRegex(GmailError, "already attempted"):
                self.gmail.send(second["id"])
            send.assert_called_once()
        self.assertEqual(self.outreach.all("status-ai"), {})

    def test_empty_signature_keeps_draft_unsendable(self):
        with patch.object(self.gmail, "access_token", return_value="test"), patch.object(self.gmail, "identity", return_value={}):
            with self.assertRaisesRegex(GmailError, "Set a signature"):
                self.gmail.preview(self.campaign, self.creator_id, self.creator, "creator@example.com", "Fortnite")

    def test_prefilled_draft_delegates_signature_and_leaves_outreach_unmarked(self):
        view = "https://mail.google.com/mail/u/0/#drafts?compose=draft"
        with patch.object(self.gmail, "status", return_value={"draftAccess": True}), patch.object(
            self.gmail, "access_token", return_value="access",
        ), patch.object(self.gmail, "identity", return_value={"isDefault": True, "signature": "<p>Medal footer</p>"}), patch(
            "gmail.google_create_draft", return_value={"viewUrl": view},
        ) as create:
            result = self.gmail.create_draft(self.campaign, self.creator, "creator@example.com", "Fortnite",
                                             "Loved the last-second save in your clip.")
        self.assertEqual(result, {"url": view})
        create.assert_called_once()
        token, payload = create.call_args.args
        self.assertEqual(token, "access")
        self.assertEqual(payload["to"], ["creator@example.com"])
        self.assertEqual(payload["subject"], "Creator x Example")
        self.assertIn("<strong>Fortnite</strong>", payload["htmlBody"])
        self.assertIn("<p>Loved the last-second save in your clip.</p><ul>", payload["htmlBody"])
        self.assertIn("Loved the last-second save in your clip.", payload["body"])
        self.assertNotIn("Medal footer", payload["htmlBody"])
        self.assertTrue(payload["includeSignature"])
        self.assertEqual(self.outreach.all("status-ai"), {})

    def test_legacy_connection_retains_send_access_until_draft_consent(self):
        with closing(sqlite3.connect(self.gmail.path)) as db, db:
            db.execute("DROP TABLE gmail_connection")
            db.execute("CREATE TABLE gmail_connection (sender TEXT, client_id TEXT, token TEXT, PRIMARY KEY(sender, client_id))")
            db.execute("INSERT INTO gmail_connection VALUES ('medal@example.com', 'test-id', 'old-token')")
        gmail = GmailOutreach(self.gmail.path)
        gmail.configured, gmail.sender, gmail.client_id = True, "medal@example.com", "test-id"
        self.assertTrue(gmail.status()["connected"])
        self.assertFalse(gmail.status()["draftAccess"])
        self.assertEqual(gmail.refresh_token(), "old-token")
        url, cookie = gmail.connect_url(urlsplit(gmail.redirect_uri).netloc)
        query = parse_qs(urlsplit(url).query)
        self.assertIn(DRAFT_SCOPE, query["scope"][0].split())
        result = {"access_token": "access", "refresh_token": "refresh", "scope": " ".join((*SCOPES, DRAFT_SCOPE))}
        with patch.object(gmail, "exchange", return_value=result), patch.object(gmail, "identity"):
            gmail.finish_connect(query["state"][0], "code", cookie)
        self.assertTrue(gmail.status()["draftAccess"])

    def test_mcp_draft_parses_streamed_response(self):
        result = {"viewUrl": "https://mail.google.com/mail/u/0/#drafts?compose=draft"}
        rpc = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": result}})
        response = io.BytesIO(f"event: message\ndata: {rpc}\n\n".encode())
        response.headers = Message()
        response.headers["Content-Type"] = "text/event-stream"
        with patch("gmail.HTTP.open", return_value=response) as request:
            self.assertEqual(google_create_draft("access", {"includeSignature": True}), result)
        sent = request.call_args.args[0]
        self.assertEqual(sent.full_url, GMAIL_MCP)
        self.assertEqual(json.loads(sent.data)["params"]["name"], "create_draft")

    def test_oauth_callback_is_bound_to_the_browser_and_single_use(self):
        self.gmail.configured = True
        self.gmail.client_id = "test-id"
        self.gmail.redirect_uri = "http://localhost:8081/api/gmail/callback"
        url, cookie = self.gmail.connect_url("localhost:8081")
        state = parse_qs(urlsplit(url).query)["state"][0]
        result = {"access_token": "access", "refresh_token": "refresh", "scope": " ".join(SCOPES)}
        with patch.object(self.gmail, "exchange", return_value=result) as exchange, patch.object(self.gmail, "identity"):
            with self.assertRaisesRegex(GmailError, "expired or was cancelled"):
                self.gmail.finish_connect(state, "code", "wrong-browser")
            exchange.assert_not_called()
            url, cookie = self.gmail.connect_url("localhost:8081")
            state = parse_qs(urlsplit(url).query)["state"][0]
            self.gmail.finish_connect(state, "code", cookie)
            with self.assertRaisesRegex(GmailError, "expired or was cancelled"):
                self.gmail.finish_connect(state, "code", cookie)
            exchange.assert_called_once()
        self.assertTrue(self.gmail.status()["connected"])
