import hashlib
import os
import io
import json
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch

import app
import providers
from search_store import SearchStore


class DiscoveryTest(unittest.TestCase):
    def test_move_imported_profile_preserves_data_and_protects_existing_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "search.sqlite3"
            store = SearchStore(path)
            profile = {"id": "TikTok:@creator", "platform": "TikTok", "profileTopic": "Love and Deepspace"}
            store.save_profiles([profile], campaign_id="status-ai")
            store.move_profile(profile["id"], "status-ai", "droid-tycoon")
            store = SearchStore(path)
            store.move_profile(profile["id"], "status-ai", "droid-tycoon")
            self.assertEqual(store.imported_profiles("status-ai"), [])
            self.assertEqual(store.imported_profiles("droid-tycoon"), [profile])
            other = {**profile, "profileTopic": "Fortnite"}
            store.save_profiles([other], campaign_id="status-ai")
            with self.assertRaisesRegex(ValueError, "already imported"):
                store.move_profile(profile["id"], "droid-tycoon", "status-ai")
            self.assertEqual(store.imported_profiles("droid-tycoon"), [profile])
            self.assertEqual(store.imported_profiles("status-ai"), [other])

    def test_searches_and_imported_profiles_are_isolated_by_campaign(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "search.sqlite3"
            store = SearchStore(path)
            legacy = {"id": "legacy", "topics": ["Fortnite"]}
            droid = {"id": "droid", "campaignId": "droid-tycoon", "topics": ["Fortnite"], "creators": []}
            status = {"id": "status", "campaignId": "status-ai", "topics": ["Fortnite"], "creators": []}
            store.save(legacy)
            store.save(droid)
            store.seed(status)
            store.save_profiles([{"id": "same", "name": "Droid"}], campaign_id="droid-tycoon")
            store.save_profiles([{"id": "same", "name": "Status"}], campaign_id="status-ai")
            store = SearchStore(path)
            self.assertEqual(store.load(), legacy)
            self.assertEqual(store.load("droid-tycoon"), droid)
            self.assertEqual(store.load("status-ai"), status)
            self.assertIsNone(store.load("another"))
            self.assertEqual(store.imported_profiles("droid-tycoon"), [{"id": "same", "name": "Droid"}])
            self.assertEqual(store.imported_profiles("status-ai"), [{"id": "same", "name": "Status"}])
            self.assertEqual(store.imported_profiles(), [])
            job = app.more_provider_job(store.load("droid-tycoon"), "droid", "Fortnite", "YouTube")
            self.assertEqual(job["campaignId"], "droid-tycoon")
            with self.assertRaises(ValueError):
                app.more_provider_job(store.load("status-ai"), "droid", "Fortnite", "YouTube")

    def test_outreach_sheet_extracts_links_across_the_tab_and_deduplicates_them(self):
        data = {"status": "ok", "table": {
            "cols": [{"label": "Name / Username"}, {"label": "Social Links"}, {"label": "Email"}],
            "rows": [
                {"c": [{"v": "one"}, {"v": "youtube.com/@One\nhttps://www.tiktok.com/@one"}, None]},
                {"c": [{"v": "A Display Name"}, {"v": "instagram.com/Two/?igsh=example"}, {"v": "Biz@Example.com"}]},
                {"c": [{"v": "@Three"}, {"v": "youtube.com/@One\nhttps://www.youtube.com/watch?v=video1&foo=bar"}, None]},
            ],
        }}
        response = io.BytesIO(("/*O_o*/\ngoogle.visualization.Query.setResponse(" + json.dumps(data) + ");").encode())
        response.headers = Message()
        response.headers["Content-Type"] = "application/javascript"
        sheet_settings = {"OUTREACH_SHEET_ID": "example-roster", "OUTREACH_SHEET_GID": "12345"}
        with patch.dict(os.environ, sheet_settings), patch.object(providers.HTTP, "open", return_value=response) as request:
            self.assertEqual(providers.outreach_sheet_profiles(), {
                "links": ["https://youtube.com/@One", "https://www.tiktok.com/@one", "https://instagram.com/Two",
                          "https://www.youtube.com/watch?v=video1"],
                "handles": ["one", "three"],
                "emailHashes": [hashlib.sha256(b"biz@example.com").hexdigest()],
                "sheetUrl": "https://docs.google.com/spreadsheets/d/example-roster/edit?gid=12345",
            })
        url = request.call_args.args[0].full_url
        self.assertIn("gid=12345", url)
        self.assertIn("range=A%3AC", url)

    def test_outreach_sheet_is_optional(self):
        with patch.dict(os.environ, {"OUTREACH_SHEET_ID": ""}), patch.object(providers.HTTP, "open") as request:
            self.assertEqual(providers.outreach_sheet_profiles(), {"configured": False})
        request.assert_not_called()

    def test_topic_list_validation(self):
        self.assertEqual(app.parse_topics("League of Legends, Genshin Impact, league  of legends"), ["League of Legends", "Genshin Impact"])
        for invalid in (", ,", "one,two,three,four,five,six", None):
            with self.assertRaises(ValueError):
                app.parse_topics(invalid)

    def test_business_label(self):
        self.assertEqual(providers.business_email("Partnership inquiries\nhello@example.com"), "hello@example.com")
        self.assertEqual(providers.business_email("Personal: hello@example.com"), "")

    def test_instagram_profile_import_deduplicates_and_keeps_unchecked_profiles(self):
        links = (
            "https://www.instagram.com/OG_HDGames\n"
            "\nhttps://instagram.com/og_hdgames/?igsh=example\n"
            "https://www.instagram.com/p/post/\n"
            "- https://www.instagram.com/luckychamuu\n"
            "https://www.instagram.com/lemniscatayoutube"
        )
        usernames, channels, tiktok, invalid, duplicates = app.parse_profile_links(links)
        self.assertFalse(channels or tiktok)
        self.assertEqual((invalid, duplicates), ([4], 1))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "search.sqlite3"
            store = SearchStore(path)
            outreach = app.OutreachStore(Path(folder) / "outreach.sqlite3")
            store.save({"id": "previous-search"})
            with patch.object(providers, "actor_rows", return_value=([
                {"username": "OG_HDGames", "fullName": "OG HDGames", "publicEmail": "contact@example.com",
                 "followersCount": 3250},
                {"username": "luckychamuu", "biography": "Personal: private@example.com"},
            ], True)) as actor:
                result = app.import_instagram_profiles(store, outreach, usernames, invalid, duplicates)
            actor.assert_called_once_with("apify~instagram-profile-scraper", {"usernames": list(usernames)}, 3)
            self.assertEqual((result["added"], result["checked"], result["found"]), (3, 2, 1))
            stored = SearchStore(path)
            first, second, third = stored.imported_profiles()
            self.assertEqual((first["name"], first["email"], first["audienceCount"]), ("OG HDGames", "contact@example.com", 3250))
            self.assertEqual((second["emailLookup"], second["email"]), ("checked", ""))
            self.assertEqual((third["emailLookup"], third["matches"]), ("unavailable", []))
            self.assertEqual(stored.load(), {"id": "previous-search"})
            self.assertIsNone(app.stored_creator(third))
            self.assertEqual(app.stored_creator(third, allow_profile_only=True)["emailLookup"], "unavailable")

            with patch.object(app, "instagram_profiles") as lookup:
                result = app.import_instagram_profiles(stored, outreach, usernames, invalid, duplicates)
            lookup.assert_not_called()
            self.assertEqual((result["added"], result["existing"], result["checked"]), (0, 3, 0))
            self.assertEqual(result["profiles"][0]["email"], "contact@example.com")

    def test_instagram_import_skips_contacted_and_saved_profiles_before_lookup(self):
        handles = ["contacted", "searched", "later", "manual", "new"]
        links = "\n".join(f"https://instagram.com/{handle}" for handle in handles)
        with tempfile.TemporaryDirectory() as folder:
            store = SearchStore(Path(folder) / "search.sqlite3")
            outreach = app.OutreachStore(Path(folder) / "outreach.sqlite3")
            outreach.update("Instagram:/@CONTACTED", "dm", True)
            outreach.set_later("Instagram:later", True, {})
            store.save({"creators": [{"platform": "Instagram", "profile": "https://www.instagram.com/Searched/"}]})
            usernames, _, _, invalid, duplicates = app.parse_profile_links(links)
            with patch.object(app, "instagram_profiles", side_effect=providers.ProviderError("Quota exhausted", "quota")) as lookup:
                result = app.import_instagram_profiles(
                    store, outreach, usernames, invalid, duplicates, browser_profiles=["https://instagram.com/manual/"],
                )
            lookup.assert_called_once_with(["new"])
            self.assertEqual((result["added"], result["existing"], result["contacted"]), (1, 3, 1))
            self.assertEqual(result["issue"], "Quota exhausted")
            self.assertEqual([row["handle"] for row in result["profiles"]], ["@new"])

    def test_instagram_and_youtube_profile_import_resolves_youtube_aliases(self):
        channel_id = "UC_x5XG1OV2P6uZZ5FSM9Ttw"
        contacted_id = "UC" + "a" * 22
        links = "\n".join((
            "https://www.instagram.com/creator/",
            "https://m.youtube.com/@Example/videos?si=value",
            f"https://www.youtube.com/channel/{channel_id}/about",
            "https://www.youtube.com/user/ContactedName",
            "https://www.youtube.com/@example",
            "https://www.youtube.com/watch?v=not-a-profile",
        ))
        channel = {"id": channel_id, "snippet": {
            "title": "Example", "customUrl": "@Example", "description": "Business: business@example.com",
        }, "statistics": {"subscriberCount": "5100"}}

        def youtube_request(base, path, params, **kwargs):
            self.assertEqual((base, path), (providers.YOUTUBE, "/channels"))
            if params.get("forUsername") == "contactedname":
                return {"items": [{"id": contacted_id}]}
            self.assertTrue(params.get("forHandle") == "@example" or params.get("id") == channel_id)
            return {"items": [channel]}

        with tempfile.TemporaryDirectory() as folder:
            store = SearchStore(Path(folder) / "search.sqlite3")
            outreach = app.OutreachStore(Path(folder) / "outreach.sqlite3")
            outreach.update("YouTube:/channel/" + contacted_id, "email", True)
            with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test"}), \
                    patch.object(providers, "request_json", side_effect=youtube_request) as request, \
                    patch.object(app, "instagram_profiles", return_value=({"creator": {}}, True)):
                result = app.import_profile_links(store, outreach, *app.parse_profile_links(links), browser_profiles=[])
            self.assertEqual(request.call_count, 3)
            self.assertEqual((result["added"], result["existing"], result["contacted"]), (2, 1, 1))
            self.assertEqual((result["invalid"], result["duplicates"], result["checked"], result["found"]), ([6], 1, 2, 1))
            row = next(row for row in result["profiles"] if row["platform"] == "YouTube")
            self.assertEqual((row["id"], row["name"], row["email"], row["audienceCount"]),
                             ("YouTube:/channel/" + channel_id, "Example", "business@example.com", 5100))
            self.assertEqual(app.stored_creator(row, allow_profile_only=True)["importPath"], "/@example")
            with patch.object(app, "youtube_profiles") as lookup:
                repeated = app.import_profile_links(
                    store, outreach, *app.parse_profile_links("https://www.youtube.com/@Example"), browser_profiles=[],
                )
            lookup.assert_not_called()
            self.assertEqual((repeated["added"], repeated["existing"]), (0, 1))

    def test_tiktok_profile_import_is_local_and_skips_known_profiles(self):
        links = "\n".join([
            "https://www.tiktok.com/@NewCreator?lang=en",
            "https://m.tiktok.com/@newcreator/",
            "https://www.tiktok.com/@newcreator/video/123456789",
            "https://www.tiktok.com/@alreadycontacted",
            "https://www.tiktok.com/@alreadyadded",
        ])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "search.sqlite3"
            store = SearchStore(path)
            outreach = app.OutreachStore(Path(folder) / "outreach.sqlite3")
            outreach.update("TikTok:AlreadyContacted", "dm", True, campaign_id="status-ai")
            with patch.object(providers, "request_json") as network:
                outcome = app.import_profile_links(store, outreach, *app.parse_profile_links(links),
                    browser_profiles=["https://www.tiktok.com/@alreadyadded"], campaign_id="status-ai",
                    profile_topic="Love and Deepspace")
            network.assert_not_called()
            self.assertEqual((outcome["added"], outcome["manual"], outcome["checked"], outcome["contacted"],
                              outcome["existing"], outcome["invalid"], outcome["duplicates"]),
                             (1, 1, 0, 1, 1, [3], 1))
            imported = SearchStore(path).imported_profiles("status-ai")
            self.assertEqual([row["profile"] for row in imported], ["https://www.tiktok.com/@newcreator"])
            self.assertEqual(imported[0]["profileTopic"], "Love and Deepspace")
            snapshot = app.stored_creator(imported[0], allow_profile_only=True)
            self.assertEqual((snapshot["emailLookup"], snapshot["profileTopic"]), ("manual", "Love and Deepspace"))
            self.assertEqual(store.imported_profiles("droid-tycoon"), [])

    def test_youtube_search_binds_channels_to_posts(self):
        responses = [
            {"items": [{"id": {"videoId": "video1"}, "snippet": {"channelId": "channel1", "title": "A post", "channelTitle": "A channel"}}]},
            {"items": [{"id": "channel1", "snippet": {"description": "Business: contact@example.com"},
                        "statistics": {"subscriberCount": "3000", "hiddenSubscriberCount": False}}]},
            {"items": [{"id": "video1", "snippet": {"channelId": "channel1",
                "description": "Business inquiries: other@example.com", "defaultAudioLanguage": "en-US"}}]},
        ]
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test"}), patch.object(providers, "request_json", side_effect=responses) as request:
            found = {}
            providers.youtube_search("League of Legends", lambda rows: app.merge_rows(found, rows))
        self.assertEqual(request.call_args_list[0].args[2]["q"], "League of Legends")
        self.assertEqual(request.call_args_list[0].args[2]["relevanceLanguage"], "en")
        self.assertEqual(request.call_args_list[0].args[2]["maxResults"], 50)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(request.call_args_list[1].args[2]["part"], "snippet,statistics")
        self.assertEqual(found["YouTube:channel1"]["audienceCount"], 3000)
        self.assertEqual(found["YouTube:channel1"]["email"], "contact@example.com")
        self.assertEqual(found["YouTube:channel1"]["matches"][0]["url"], "https://www.youtube.com/watch?v=video1")
        self.assertEqual(found["YouTube:channel1"]["matches"][0]["audioLanguage"], "en-US")

    def test_youtube_uses_labeled_video_contact_and_links_to_source(self):
        responses = [
            {"items": [
                {"id": {"videoId": "video1"}, "snippet": {"channelId": "channel1", "channelTitle": "A channel"}},
                {"id": {"videoId": "video2"}, "snippet": {"channelId": "channel1", "channelTitle": "A channel"}},
                {"id": {"videoId": "video3"}, "snippet": {"channelId": "channel2", "channelTitle": "B channel"}},
            ]},
            {"items": [{"id": "channel1", "snippet": {"description": "Creator bio"},
                        "statistics": {"subscriberCount": "3000", "hiddenSubscriberCount": True}}]},
            {"items": [
                {"id": "video1", "snippet": {"channelId": "channel1", "description": "Sponsored by another brand: promo@example.com", "defaultAudioLanguage": "ja"}},
                {"id": "video2", "snippet": {"channelId": "channel1", "description": "► MAIL PRO : creator@example.com"}},
                {"id": "video3", "snippet": {"channelId": "someone_else", "description": "Business inquiries: wrong@example.com", "defaultAudioLanguage": "en"}},
            ]},
        ]
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test"}), patch.object(providers, "request_json", side_effect=responses) as request:
            found = {}
            providers.youtube_search("Genshin Impact", lambda rows: app.merge_rows(found, rows))
        self.assertEqual(request.call_args.args[1], "/videos")
        self.assertEqual(request.call_args.args[2]["id"], "video1,video2,video3")
        self.assertEqual(found["YouTube:channel1"]["email"], "creator@example.com")
        self.assertIsNone(found["YouTube:channel1"].get("audienceCount"))
        self.assertEqual(found["YouTube:channel1"]["emailSourceUrl"], "https://www.youtube.com/watch?v=video2")
        self.assertEqual(len(found["YouTube:channel1"]["matches"]), 2)
        self.assertEqual(found["YouTube:channel1"]["matches"][0]["audioLanguage"], "ja")
        self.assertNotIn("audioLanguage", found["YouTube:channel1"]["matches"][1])
        self.assertEqual(found["YouTube:channel2"]["email"], "")
        self.assertNotIn("audioLanguage", found["YouTube:channel2"]["matches"][0])
        self.assertTrue(found["YouTube:channel2"]["contactCheck"].endswith("/about"))

    def test_legacy_youtube_search_recovers_the_next_page(self):
        responses = [{"nextPageToken": "page2", "items": []}, {"nextPageToken": "page3", "items": []}]
        with patch.dict(os.environ, {"YOUTUBE_API_KEY": "test"}), patch.object(providers, "request_json", side_effect=responses) as request:
            next_page = providers.youtube_search("Genshin Impact", lambda rows: self.fail("No items expected"),
                                                 skip_first=True, language=None, page_size=providers.LEGACY_YOUTUBE_PAGE_SIZE)
        self.assertEqual(next_page, "page3")
        self.assertNotIn("pageToken", request.call_args_list[0].args[2])
        self.assertEqual(request.call_args_list[1].args[2]["pageToken"], "page2")
        for call in request.call_args_list:
            self.assertNotIn("relevanceLanguage", call.args[2])
            self.assertEqual(call.args[2]["maxResults"], 10)

    def test_next_page_appends_and_deduplicates_existing_creators(self):
        topic = "Genshin Impact"

        def row(channel, video):
            return providers.make_row("YouTube", channel, "", channel, "https://www.youtube.com/channel/" + channel,
                                      topic, video, "https://www.youtube.com/watch?v=" + video, video, "")

        def next_page(actual_topic, publish, *, page_token, skip_first, language, page_size):
            self.assertEqual((actual_topic, page_token, skip_first, language, page_size), (topic, "page2", False, "en", 50))
            publish([row("old", "first"), row("old", "second"), row("new", "third")])
            return None

        def unrelated(*args, **kwargs):
            self.fail("An additional YouTube page must not run Instagram.")

        latest = {"id": "existing", "topics": [topic], "creators": [row("old", "first")],
                  "youtubePages": {topic: "page2"}, "youtubeSearchLanguage": "en", "youtubePageSize": 50}
        job = app.more_provider_job(latest, "existing", topic, "YouTube")
        with tempfile.TemporaryDirectory() as folder, patch.dict(app.ADAPTERS, {"YouTube": next_page, "Instagram": unrelated}), patch.object(app, "LATEST_ERRORS", {}):
            store = SearchStore(Path(folder) / "search.sqlite3")
            app.run_job(job, store)
            restored = store.load()
        self.assertEqual(restored["addedCreators"], 1)
        self.assertEqual(restored["youtubePages"], {topic: None})
        self.assertEqual(restored["youtubeSearchLanguage"], "en")
        self.assertEqual(restored["youtubePageSize"], 50)
        self.assertEqual([item["id"] for item in restored["creators"][0]["matches"]], ["first", "second"])
        with self.assertRaisesRegex(ValueError, "no more"):
            app.more_provider_job(restored, restored["id"], topic, "YouTube")

    def test_saved_youtube_search_without_page_size_keeps_legacy_size(self):
        topic = "Genshin Impact"
        latest = {"id": "existing", "topics": [topic], "creators": [],
                  "youtubePages": {topic: "page2"}, "youtubeSearchLanguage": "en"}
        job = app.more_provider_job(latest, "existing", topic, "YouTube")
        self.assertEqual(job["youtubePageSize"], 10)

    def test_instagram_load_more_increases_limit_and_stops_on_duplicate_batch(self):
        topic = "Genshin Impact"
        row = providers.make_row("Instagram", "old", "@old", "Old", "https://www.instagram.com/old/",
                                  topic, "first", "https://www.instagram.com/p/first/", "First", "")

        def instagram(actual_topic, publish, *, limit, known_creators):
            self.assertEqual((actual_topic, limit, known_creators), (topic, 15, {"Instagram:old"}))
            publish([row])

        def unrelated(*args, **kwargs):
            self.fail("An additional Instagram batch must not run YouTube.")

        latest = {"id": "existing", "topics": [topic], "creators": [row],
                  "instagramLimits": {topic: 10}, "youtubePages": {topic: "page2"}}
        job = app.more_provider_job(latest, "existing", topic, "Instagram")
        with tempfile.TemporaryDirectory() as folder, patch.dict(app.ADAPTERS, {"YouTube": unrelated, "Instagram": instagram}), patch.object(app, "LATEST_ERRORS", {}):
            store = SearchStore(Path(folder) / "search.sqlite3")
            app.run_job(job, store)
            restored = store.load()
        self.assertEqual(restored["addedCreators"], 0)
        self.assertEqual(restored["instagramLimits"], {topic: None})
        self.assertEqual(restored["youtubePages"], {topic: "page2"})
        self.assertEqual(len(restored["creators"]), 1)

    def test_instagram_posts_survive_enrichment_failure(self):
        record = {"ownerUsername": "creator", "url": "https://www.instagram.com/p/post1/", "caption": "Topic guide"}
        pipeline = [([record], True), ([], True), providers.ProviderError("Quota exhausted.", "quota")]
        with patch.object(providers, "actor_rows", side_effect=pipeline):
            found = {}
            with self.assertRaises(providers.ProviderError):
                providers.instagram_search("Genshin Impact", lambda rows: app.merge_rows(found, rows))
        row = found["Instagram:creator"]
        self.assertEqual(row["dm"], "https://ig.me/m/creator")
        self.assertEqual(row["matches"][0]["topics"], ["Genshin Impact"])
        self.assertEqual(row["email"], "")

    def test_instagram_enrichment_reports_public_follower_count(self):
        record = {"ownerUsername": "creator", "url": "https://www.instagram.com/p/post1/"}
        profile = {"username": "creator", "followersCount": 3000}
        with patch.object(providers, "actor_rows", side_effect=[([record], True), ([], True), ([profile], True)]):
            found = {}
            providers.instagram_search("Genshin Impact", lambda batch: app.merge_rows(found, batch))
        self.assertEqual(found["Instagram:creator"]["audienceCount"], 3000)

    def test_apify_quota_leaves_youtube_and_keeps_both_topics(self):
        found = {}

        def youtube(topic, publish):
            row = providers.make_row("YouTube", "channel1", "", "Channel", "https://www.youtube.com/channel/channel1",
                                     topic, "video1", "https://www.youtube.com/watch?v=video1", "Video", "")
            publish([row])

        def exhausted(topic, publish):
            raise providers.ProviderError("Quota exhausted.", "quota")

        topics = ["League of Legends", "Genshin Impact"]
        job = {
            "status": "running", "creators": found,
            "tasks": [{"platform": platform, "topic": topic, "status": "queued"}
                      for topic in topics for platform in app.ADAPTERS],
        }
        with tempfile.TemporaryDirectory() as folder, patch.dict(app.ADAPTERS, {"YouTube": youtube, "Instagram": exhausted}), patch.object(app, "LATEST_ERRORS", {}):
            path = Path(folder) / "search.sqlite3"
            app.run_job(job, SearchStore(path))
            restored = SearchStore(path).load()
            self.assertEqual(restored["status"], "done")
            self.assertEqual(restored["creators"][0]["matches"][0]["topics"], topics)
        self.assertEqual(job["status"], "done")
        self.assertEqual(len(found), 1)
        self.assertEqual(found["YouTube:channel1"]["matches"][0]["topics"], topics)
        self.assertEqual([(task["platform"], task["status"]) for task in job["tasks"]],
                         [("YouTube", "done"), ("Instagram", "quota"), ("YouTube", "done"), ("Instagram", "quota")])

    def test_failed_search_without_rows_preserves_previous_results(self):
        def unavailable(topic, publish):
            raise providers.ProviderError("Unavailable.", "quota")

        previous = {"id": "older", "status": "done", "creators": [{"id": "previous"}]}
        job = {"id": "newer", "status": "running", "creators": {},
               "tasks": [{"platform": name, "topic": "Genshin Impact", "status": "queued"} for name in app.ADAPTERS]}
        with tempfile.TemporaryDirectory() as folder, patch.dict(app.ADAPTERS, {name: unavailable for name in app.ADAPTERS}), patch.object(app, "LATEST_ERRORS", {}):
            store = SearchStore(Path(folder) / "search.sqlite3")
            store.save(previous)
            app.run_job(job, store)
            self.assertEqual(store.load(), previous)

    def test_browser_archive_seeds_empty_database_without_replacing_results(self):
        topic = "Genshin Impact"
        creator = providers.make_row(
            "YouTube", "example", "@example", "Example", "https://www.youtube.com/channel/example",
            topic, "video", "https://www.youtube.com/watch?v=video", "Example video", "",
            email="business@example.com", source="YouTube video description",
        )
        creator["emailSourceUrl"] = creator["matches"][0]["url"]
        creator["matches"][0]["audioLanguage"] = "en"
        creator["audienceCount"] = 3000
        creator["matches"].append({"url": "javascript:alert(1)", "topics": [topic]})
        incoming = {"creators": [creator], "finishedAt": "2026-11-28T06:00:00+00:00", "topics": [topic]}
        with tempfile.TemporaryDirectory() as folder:
            store = SearchStore(Path(folder) / "search.sqlite3")
            first = app.archived_search(incoming)
            store.seed(first)
            store.seed(app.archived_search(incoming))
            snapshot = store.load()
        self.assertEqual(snapshot, first)
        self.assertEqual(snapshot["topics"], [topic])
        self.assertEqual(snapshot["creators"][0]["email"], creator["email"])
        self.assertEqual(snapshot["creators"][0]["emailSourceUrl"], creator["emailSourceUrl"])
        self.assertEqual(len(snapshot["creators"][0]["matches"]), 1)
        self.assertEqual(snapshot["creators"][0]["matches"][0]["audioLanguage"], "en")
        self.assertEqual(snapshot["creators"][0]["audienceCount"], 3000)


if __name__ == "__main__":
    unittest.main()
