import tempfile
import unittest
from pathlib import Path

from outreach import BUILTIN_CAMPAIGNS, OutreachStore, validate_ignore, validate_update


class OutreachTest(unittest.TestCase):
    def test_off_topic_matches_survive_restart_and_restore_independently(self):
        key = "YouTube:sample"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "outreach.sqlite3"
            store = OutreachStore(path)
            for campaign, topic in (("status-ai", "gta"), ("status-ai", "roblox"), ("droid-tycoon", "gta")):
                creator = {"name": "Creator", "matches": [{"topics": [topic]}]}
                store.set_off_topic(campaign, key, topic, creator, True)
                store.set_off_topic(campaign, key, topic, creator, True)
            reopened = OutreachStore(path)
            self.assertEqual(len(reopened.off_topic()), 3)
            reopened.set_off_topic("status-ai", key, "gta", None, False)
            self.assertCountEqual(
                [(record["campaignId"], record["topic"]) for record in reopened.off_topic()],
                [("status-ai", "roblox"), ("droid-tycoon", "gta")],
            )

    def test_joined_creators_persist_independently_by_campaign(self):
        creator_id = "Instagram:creator"
        creator = {"name": "Creator", "profile": "https://www.instagram.com/creator/"}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "outreach.sqlite3"
            store = OutreachStore(path)
            emailed = store.update(creator_id, "email", True, campaign_id="status-ai")
            first = store.set_joined("status-ai", creator_id, True, creator)
            self.assertEqual(store.set_joined("status-ai", creator_id, True, creator), first)
            second = store.set_joined("droid-tycoon", creator_id, True, creator)

            reopened = OutreachStore(path)
            self.assertCountEqual(reopened.joined(), [first, second])
            reopened.set_joined("status-ai", creator_id, False, None)
            self.assertEqual(reopened.joined(), [second])
            self.assertEqual(reopened.all("status-ai"), {creator_id: emailed})
            self.assertEqual(reopened.all("droid-tycoon"), {})

    def test_campaigns_can_share_a_game_and_keep_independent_outreach(self):
        creator = "Instagram:@creator"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "outreach.sqlite3"
            store = OutreachStore(path)
            campaign = store.save_campaign({
                "name": "Another campaign", "games": ["Fortnite", "fortnite", "Minecraft"],
                "templates": {"subject": "{{campaign}}", "email": "{{game}}", "dm": "Hello {{creator}}"},
            })
            self.assertEqual(campaign["games"], ["Fortnite", "Minecraft"])
            previous = store.update(creator, "dm", True)
            marked = store.update(creator, "email", True, {"name": "Creator"}, campaign_id=campaign["id"])
            store.update(creator, "dm", True, campaign_id="droid-tycoon")
            store = OutreachStore(path)
            self.assertEqual(store.all(), {creator: previous})
            self.assertEqual(store.all(campaign["id"]), {creator: marked})
            self.assertEqual(list(store.all("droid-tycoon")[creator]), ["dm"])
            self.assertEqual(store.all("status-ai"), {})
            store.update(creator, "email", False, campaign_id=campaign["id"])
            self.assertEqual(store.all(campaign["id"]), {})
            self.assertIn(creator, store.creators())

    def test_legacy_templates_import_once_and_cannot_overwrite_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            store = OutreachStore(Path(folder) / "outreach.sqlite3")
            defaults = next(row for row in BUILTIN_CAMPAIGNS if row["id"] == "droid-tycoon")
            store.import_legacy_templates({"droid-tycoon": {"email": "My previous template"}})
            imported = next(row for row in store.campaigns() if row["id"] == "droid-tycoon")
            self.assertEqual(imported["templates"], {**defaults["templates"], "email": "My previous template"})
            updated = store.save_campaign({**imported, "name": "Renamed Droid campaign"}, imported["id"])
            self.assertEqual(updated["id"], "droid-tycoon")
            store.import_legacy_templates({"droid-tycoon": {"email": "Stale template"}})
            self.assertIn(updated, store.campaigns())
            with self.assertRaisesRegex(ValueError, "name already exists"):
                store.save_campaign({**updated, "name": "STATUS AI"})
            with self.assertRaisesRegex(ValueError, "campaign changed"):
                store.save_campaign(imported, imported["id"])

    def test_channels_survive_reopening_and_clear_independently(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "outreach.sqlite3"
            store = OutreachStore(path)
            creator = "TikTok:@creator"
            emailed = store.update(creator, "email", True)["email"]
            both = store.update(creator, "dm", True)
            self.assertEqual(store.update(creator, "email", True), both)
            self.assertEqual(both["email"], emailed)
            reopened = OutreachStore(path)
            self.assertEqual(reopened.all(), {creator: both})
            self.assertEqual(reopened.update(creator, "email", False), {"dm": both["dm"]})
            self.assertEqual(reopened.update(creator, "dm", False), {})
            self.assertEqual(reopened.all(), {})

    def test_mark_payload_requires_valid_creator_channel_and_boolean(self):
        row = {"creatorId": "Instagram:@creator", "channel": "dm", "marked": True}
        self.assertEqual(validate_update(row), ("Instagram:@creator", "dm", True))
        for item in (
            dict(row, creatorId="Other:@creator"),
            dict(row, creatorId="YouTube:/channel/abc"),
            dict(row, channel=["dm"]),
            dict(row, marked=1),
        ):
            with self.assertRaises(ValueError):
                validate_update(item)

    def test_ignore_is_persistent_and_independent_of_outreach_marks(self):
        creator = "YouTube:/channel/test"
        update = validate_ignore({"creatorId": creator, "ignored": True, "name": "Example"})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "outreach.sqlite3"
            store = OutreachStore(path)
            marked = store.update(creator, "email", True)
            store.set_ignored(*update)
            store.set_ignored(*update)
            reopened = OutreachStore(path)
            self.assertEqual(reopened.ignored(), {creator: "Example"})
            self.assertEqual(reopened.all(), {creator: marked})
            reopened.set_ignored(*validate_ignore({"creatorId": creator, "ignored": False}))
            self.assertEqual(reopened.ignored(), {})
            self.assertEqual(reopened.all(), {creator: marked})
        with self.assertRaises(ValueError):
            validate_ignore({"creatorId": creator, "ignored": "true"})

    def test_contact_later_and_contacted_keep_creator_details_independently(self):
        creator_id = "YouTube:/channel/example"
        creator = {"name": "Example", "matches": [{"id": "first-video"}]}
        updated = {"name": "Example", "matches": [{"id": "second-video"}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "outreach.sqlite3"
            store = OutreachStore(path)
            store.set_later(creator_id, True, creator)
            self.assertEqual(store.all(), {})
            marked = store.update(creator_id, "email", True, updated)
            store = OutreachStore(path)
            self.assertEqual(store.creators(), {creator_id: {"creator": updated, "later": True}})
            store.set_later(creator_id, False, None)
            self.assertEqual(store.all(), {creator_id: marked})
            self.assertEqual(store.creators(), {creator_id: {"creator": updated, "later": False}})
            store.update(creator_id, "email", False)
            self.assertEqual(store.creators(), {})
            store.set_later(creator_id, True, creator)
            store.update(creator_id, "email", False)
            self.assertEqual(store.creators(), {creator_id: {"creator": creator, "later": True}})


if __name__ == "__main__":
    unittest.main()
