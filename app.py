"""Local HTTP server for Creator Finder."""

import copy
import json
import os
import re
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from gmail import GmailError, GmailOutreach
from outreach import OutreachStore, creator_id_from, validate_ignore, validate_update
from providers import (
    ADAPTERS, EMAIL, INSTAGRAM_BATCH_SIZE, LEGACY_YOUTUBE_PAGE_SIZE, YOUTUBE_PAGE_SIZE,
    ProviderError, audience_count, check_provider, outreach_sheet_profiles, provider_url,
)
from providers import YOUTUBE_CHANNEL_ID, enrich_instagram_profile, enrich_youtube_profile, instagram_profiles, youtube_profiles
from search_store import SearchStore

PUBLIC = Path(__file__).parent / "public"
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/medal-logo.png": ("medal-logo.png", "image/png"),
}
LOCK = threading.Lock()
PROFILE_IMPORT_LOCK = threading.Lock()
JOBS = {}
LATEST_ERRORS = {}
CREATOR_HOSTS = {
    "YouTube": {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"},
    "TikTok": {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"},
    "Instagram": {"instagram.com", "www.instagram.com"},
}
INSTAGRAM_RESERVED_PATHS = {
    "about", "accounts", "api", "challenge", "developer", "direct", "directory", "explore",
    "legal", "p", "privacy", "reel", "reels", "stories", "terms", "tv", "web",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def parse_topics(value):
    if not isinstance(value, str) or len(value) > 500:
        raise ValueError("Enter up to five comma-separated topics.")
    unique = {}
    for value in value.split(","):
        topic = " ".join(value.split())
        if topic:
            unique.setdefault(topic.casefold(), topic)
    if not 1 <= len(unique) <= 5 or any(len(topic) > 100 for topic in unique.values()):
        raise ValueError("Enter one to five topics, each up to 100 characters.")
    return list(unique.values())


def instagram_username(link):
    url = provider_url(link, CREATOR_HOSTS["Instagram"]) if not re.search(r"\s", link) else ""
    match = re.fullmatch(r"/([A-Za-z0-9_.]{1,30})/?", urlsplit(url).path)
    username = match[1].lower() if match else ""
    if username.strip(".") != username or ".." in username or username in INSTAGRAM_RESERVED_PATHS:
        return ""
    return username


def youtube_channel_path(link):
    url = provider_url(link, CREATOR_HOSTS["YouTube"] - {"youtu.be"}) if not re.search(r"\s", link) else ""
    match = re.fullmatch(r"(/(?:@[\w.·-]{1,100}|(?:channel|user)/[\w.-]{1,100}))"
                         r"(?:/(?:about|featured|videos|shorts|streams|playlists|community|posts))?/?",
                         unquote(urlsplit(url).path))
    if not match:
        return ""
    path = match[1]
    if path.startswith("/channel/"):
        return path if YOUTUBE_CHANNEL_ID.fullmatch(path.rsplit("/", 1)[1]) else ""
    return path.lower()


def tiktok_username(link):
    url = provider_url(link, {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}) if not re.search(r"\s", link) else ""
    match = re.fullmatch(r"/@([A-Za-z0-9_.]{1,100})/?", urlsplit(url).path)
    return match[1].lower() if match else ""


def parse_profile_links(value):
    if not isinstance(value, str):
        raise ValueError("Paste Instagram, TikTok, or YouTube profile links, one per line.")
    lines = [(number, line.strip().removeprefix("- ").strip())
             for number, line in enumerate(value.splitlines(), 1) if line.strip()]
    if not 1 <= len(lines) <= 50:
        raise ValueError("Enter 1 to 50 profile links, one per line.")
    usernames = {}
    channels = {}
    tiktok = {}
    invalid = []
    duplicates = 0
    for number, line in lines:
        username = instagram_username(line)
        channel_path = youtube_channel_path(line) if not username else ""
        tiktok_handle = tiktok_username(line) if not username and not channel_path else ""
        if not username and not channel_path and not tiktok_handle:
            invalid.append(number)
        elif username in usernames or channel_path in channels or tiktok_handle in tiktok:
            duplicates += 1
        elif username:
            usernames[username] = {
                "id": "Instagram:@" + username, "platform": "Instagram", "handle": "@" + username,
                "name": "@" + username, "profile": f"https://www.instagram.com/{username}/",
                "email": "", "emailLookup": "unavailable", "matches": [],
            }
        elif channel_path:
            profile = "https://www.youtube.com" + quote(channel_path, safe="/@")
            account = channel_path.rsplit("/", 1)[1]
            channels[channel_path] = {
                "id": "YouTube:" + channel_path, "platform": "YouTube", "name": account,
                "handle": account if account.startswith("@") else "", "profile": profile,
                "importPath": channel_path, "contactCheck": profile + "/about",
                "email": "", "emailLookup": "unavailable", "matches": [],
            }
        else:
            handle = "@" + tiktok_handle
            tiktok[tiktok_handle] = {
                "id": "TikTok:" + handle, "platform": "TikTok", "handle": handle, "name": handle,
                "profile": "https://www.tiktok.com/" + handle, "email": "", "emailLookup": "manual", "matches": [],
            }
    if not (usernames or channels or tiktok):
        raise ValueError("Use an Instagram profile, TikTok @handle profile, or YouTube channel URL.")
    return usernames, channels, tiktok, invalid, duplicates


def instagram_accounts(creator_ids):
    return {creator_id.split(":", 1)[1].lower().removeprefix("/").removeprefix("@")
            for creator_id in creator_ids if creator_id.startswith("Instagram:")}


def import_instagram_profiles(store, outreach, usernames, invalid, duplicates, browser_profiles=(), *, campaign_id=None):
    contacted = instagram_accounts(outreach.all(campaign_id))
    latest = store.load(campaign_id) or {}
    profiles = store.imported_profiles(campaign_id) + latest.get("creators", [])
    existing = {instagram_username(row["profile"]) for row in profiles if row["platform"] == "Instagram"}
    existing.update(instagram_accounts(outreach.creators()) if campaign_id is None else ())
    existing.update(instagram_username(link) for link in browser_profiles)
    already_contacted = len(usernames.keys() & contacted)
    already_saved = len((usernames.keys() & existing) - contacted)
    new_profiles = {name: row for name, row in usernames.items() if name not in contacted and name not in existing}
    added = store.save_profiles(reversed(list(new_profiles.values())), campaign_id=campaign_id) if new_profiles else 0
    issue = ""
    checked = []
    if added:
        try:
            results, completed = instagram_profiles(list(new_profiles))
            for username, row in new_profiles.items():
                if username in results:
                    enrich_instagram_profile(row, results[username])
                    row["emailLookup"] = "checked"
                    checked.append(row)
            if not completed:
                issue = "Instagram profile lookup stopped early."
        except ProviderError as error:
            issue = str(error)
        store.save_profiles(checked, update=True, campaign_id=campaign_id)
    return {
        "profiles": store.imported_profiles(campaign_id), "added": added, "existing": already_saved,
        "contacted": already_contacted,
        "invalid": invalid, "duplicates": duplicates, "checked": len(checked),
        "found": sum(bool(row["email"]) for row in checked), "issue": issue,
    }


def youtube_account_keys(creator_id, row):
    keys = set()
    if creator_id.startswith("YouTube:"):
        account = creator_id.split(":", 1)[1]
        if YOUTUBE_CHANNEL_ID.fullmatch(account):
            account = "/channel/" + account
        else:
            account = "/" + account.lstrip("/")
        keys.add(account.lower() if account.startswith(("/@", "/user/")) else account)
    if row.get("platform") == "YouTube":
        profile_path = youtube_channel_path(row["profile"])
        if profile_path:
            keys.add(profile_path)
        if row.get("handle", "").startswith("@"):
            keys.add("/" + row["handle"].lower())
        if row.get("importPath"):
            keys.add(row["importPath"])
    return keys


def import_youtube_profiles(store, outreach, channels, browser_profiles, *, campaign_id=None):
    contacted = set()
    existing = {path for link in browser_profiles if (path := youtube_channel_path(link))}
    statuses = outreach.all(campaign_id)
    for creator_id in statuses:
        contacted.update(youtube_account_keys(creator_id, {}))
    for creator_id, snapshot in outreach.creators().items():
        keys = youtube_account_keys(creator_id, snapshot.get("creator") or {})
        if creator_id in statuses:
            contacted.update(keys)
        elif campaign_id is None:
            existing.update(keys)
    for row in store.imported_profiles(campaign_id) + (store.load(campaign_id) or {}).get("creators", []):
        existing.update(youtube_account_keys(row["id"], row))

    pending = [path for path in channels if path not in contacted and path not in existing]
    profiles, issue = {}, ""
    if pending:
        try:
            profiles, issue = youtube_profiles(pending)
        except ProviderError as error:
            issue = str(error)

    already_contacted = 0
    already_saved = 0
    new_profiles = []
    for path, row in sorted(channels.items(), key=lambda item: item[0] not in profiles):
        profile = profiles.get(path)
        if profile:
            channel_path = "/channel/" + profile["id"]
            row["id"] = "YouTube:" + channel_path
            row["profile"] = "https://www.youtube.com" + channel_path
            row["contactCheck"] = row["profile"] + "/about"
            row["emailLookup"] = "checked"
            enrich_youtube_profile(row, profile)
        keys = youtube_account_keys(row["id"], row)
        if keys & contacted:
            already_contacted += 1
        elif keys & existing:
            already_saved += 1
        else:
            new_profiles.append(row)
            existing.update(keys)
    added = store.save_profiles(reversed(new_profiles), campaign_id=campaign_id) if new_profiles else 0
    return {
        "added": added, "existing": already_saved, "contacted": already_contacted,
        "checked": sum(row["emailLookup"] == "checked" for row in new_profiles),
        "found": sum(bool(row["email"]) for row in new_profiles), "issue": issue,
    }


def import_tiktok_profiles(store, outreach, usernames, browser_profiles, *, campaign_id=None):
    contacted = {key.split(":", 1)[1].lstrip("/@").lower() for key in outreach.all(campaign_id) if key.startswith("TikTok:")}
    profiles = store.imported_profiles(campaign_id) + (store.load(campaign_id) or {}).get("creators", [])
    existing = {tiktok_username(row["profile"]) for row in profiles if row["platform"] == "TikTok"}
    existing.update(tiktok_username(link) for link in browser_profiles)
    pending = [row for username, row in usernames.items() if username not in contacted and username not in existing]
    added = store.save_profiles(reversed(pending), campaign_id=campaign_id) if pending else 0
    return {"added": added, "manual": added, "contacted": len(usernames.keys() & contacted),
            "existing": len((usernames.keys() & existing) - contacted)}


def import_profile_links(store, outreach, usernames, channels, tiktok, invalid, duplicates, browser_profiles, *,
                         campaign_id=None, profile_topic=""):
    if profile_topic:
        for profiles in (usernames, channels, tiktok):
            for row in profiles.values():
                row["profileTopic"] = profile_topic
    instagram = import_instagram_profiles(store, outreach, usernames, invalid, duplicates, browser_profiles,
                                         campaign_id=campaign_id) if usernames else {}
    youtube = import_youtube_profiles(store, outreach, channels, browser_profiles, campaign_id=campaign_id) if channels else {}
    tiktok_result = import_tiktok_profiles(store, outreach, tiktok, browser_profiles, campaign_id=campaign_id) if tiktok else {}
    counts = {key: sum(source.get(key, 0) for source in (instagram, youtube, tiktok_result))
              for key in ("added", "existing", "contacted", "checked", "found", "manual")}
    issue = " ".join(platform["issue"] for platform in (instagram, youtube) if platform.get("issue"))
    return {**counts, "profiles": store.imported_profiles(campaign_id), "invalid": invalid, "duplicates": duplicates, "issue": issue}


def merge_rows(destination, rows):
    for row in rows:
        record = destination.get(row["id"])
        if record is None:
            destination[row["id"]] = copy.deepcopy(row)
            continue
        for field in ("name", "handle", "profile", "dm", "contactCheck"):
            if row[field]:
                record[field] = row[field]
        if row.get("audienceCount") is not None:
            record["audienceCount"] = row["audienceCount"]
        if row["email"]:
            record["email"] = row["email"]
            record["emailSource"] = row["emailSource"]
            record["emailSourceUrl"] = row.get("emailSourceUrl", "")
        existing = {item["id"]: item for item in record["matches"]}
        for item in row["matches"]:
            if item["id"] in existing:
                match = existing[item["id"]]
                topics = match["topics"]
                topics[:] = list(dict.fromkeys(topics + item["topics"]))
                if item.get("audioLanguage"):
                    match["audioLanguage"] = item["audioLanguage"]
            else:
                record["matches"].append(copy.deepcopy(item))


def job_snapshot(job):
    return {**job, "creators": list(job["creators"].values())}


def more_provider_job(latest, search_id, topic, platform):
    if not latest or search_id != latest["id"]:
        raise ValueError("The latest results changed. Refresh the page before loading more.")
    if topic not in latest["topics"]:
        raise ValueError("Choose a topic from the latest search.")
    if platform not in ADAPTERS:
        raise ValueError("Choose YouTube or Instagram for an additional batch.")
    youtube_pages = latest.get("youtubePages", {})
    instagram_limits = latest.get("instagramLimits", {})
    cursor = youtube_pages if platform == "YouTube" else instagram_limits
    if topic in cursor and cursor[topic] is None:
        raise ValueError(f"{platform} has no more results for this topic.")
    return {
        "id": uuid.uuid4().hex, "status": "running", "startedAt": now(),
        "topics": latest["topics"], "creators": {row["id"]: row for row in latest["creators"]},
        "tasks": [{"platform": platform, "topic": topic, "status": "queued"}],
        "append": True, "youtubePages": dict(youtube_pages), "instagramLimits": dict(instagram_limits),
        "youtubeSearchLanguage": latest.get("youtubeSearchLanguage"),
        "youtubePageSize": latest.get("youtubePageSize", LEGACY_YOUTUBE_PAGE_SIZE),
        "campaignId": latest.get("campaignId"),
    }


def field(item, key, limit):
    value = item.get(key)
    return value[:limit] if isinstance(value, str) else ""


def stored_creator(item, saved_at="", *, allow_profile_only=False):
    if not isinstance(item, dict) or not isinstance(item.get("matches"), list):
        return None
    platform = field(item, "platform", 20)
    hosts = CREATOR_HOSTS.get(platform, set())
    profile = provider_url(field(item, "profile", 1500), hosts)
    if not profile:
        return None
    matches = []
    for match in item["matches"][:60]:
        if not isinstance(match, dict) or not isinstance(match.get("topics"), list):
            continue
        url = provider_url(field(match, "url", 1500), hosts)
        tags = [tag[:100] for tag in match["topics"][:20] if isinstance(tag, str) and tag.strip()]
        if url and tags:
            matches.append({
                "id": field(match, "id", 1500) or url, "url": url, "topics": tags,
                "title": field(match, "title", 350) or "View matching content",
                "published": field(match, "published", 40), "savedAt": saved_at or field(match, "savedAt", 40),
                "audioLanguage": field(match, "audioLanguage", 40),
            })
    email_lookup = item.get("emailLookup")
    imported = ((platform in {"Instagram", "YouTube"} and email_lookup in ("checked", "unavailable")) or
                (platform == "TikTok" and email_lookup == "manual" and tiktok_username(profile)))
    if matches or (allow_profile_only and imported):
        email = field(item, "email", 254)
        dm_hosts = {"ig.me"} if platform == "Instagram" else {"tiktok.com", "www.tiktok.com"} if platform == "TikTok" else set()
        creator = {
            "platform": platform, "profile": profile, "id": field(item, "id", 400) or platform + ":" + profile,
            "name": field(item, "name", 150) or profile, "handle": field(item, "handle", 100),
            "audienceCount": audience_count(item.get("audienceCount")),
            "email": email if EMAIL.fullmatch(email) else "", "emailSource": field(item, "emailSource", 100),
            "emailSourceUrl": provider_url(field(item, "emailSourceUrl", 1500), hosts),
            "contactCheck": provider_url(field(item, "contactCheck", 1500), hosts),
            "dm": provider_url(field(item, "dm", 1500), dm_hosts), "matches": matches,
        }
        if imported:
            creator["emailLookup"] = email_lookup
            if profile_topic := field(item, "profileTopic", 100).strip():
                creator["profileTopic"] = profile_topic
            if platform == "YouTube":
                creator["importPath"] = field(item, "importPath", 150)
        return creator


def archived_search(data):
    if not isinstance(data, dict) or not isinstance(data.get("creators"), list) or not isinstance(data.get("topics"), list):
        raise ValueError("Invalid browser archive.")
    saved_at = field(data, "finishedAt", 40)
    if not saved_at or datetime.fromisoformat(saved_at).tzinfo is None:
        raise ValueError("Invalid browser archive date.")
    topics = parse_topics(", ".join(topic for topic in data["topics"] if isinstance(topic, str)))
    creators = [creator for item in data["creators"][:200] if (creator := stored_creator(item, saved_at))]
    if not creators:
        raise ValueError("No usable search results in the browser archive.")
    return {
        "id": uuid.uuid4().hex, "status": "done", "topics": topics,
        "startedAt": saved_at, "finishedAt": saved_at, "creators": creators, "tasks": [],
    }


def save_results(store, job):
    try:
        snapshot = job_snapshot(job)
        snapshot.pop("storageError", None)
        store.save(snapshot)
        job.pop("storageError", None)
    except sqlite3.Error:
        job["storageError"] = "Could not save the search results to the database."


def run_job(job, store):
    append = job.get("append", False)
    previous_count = len(job["creators"])
    published_page = False

    def run_lane(platform):
        unavailable = None
        for task in job["tasks"]:
            if task["platform"] != platform:
                continue
            if unavailable:
                with LOCK:
                    task.update(unavailable)
                continue
            topic = task["topic"]
            with LOCK:
                task["status"] = "running"

            def publish(rows):
                nonlocal published_page
                with LOCK:
                    merge_rows(job["creators"], rows)
                    if rows:
                        published_page = True
                        save_results(store, job)

            try:
                adapter = ADAPTERS[platform]
                instagram_limit = INSTAGRAM_BATCH_SIZE
                if append and platform == "YouTube":
                    pages = job["youtubePages"]
                    normalized_topic = topic.casefold()
                    skip_first = topic not in pages and any(
                        row["platform"] == "YouTube" and any(
                            tag.casefold() == normalized_topic for match in row["matches"] for tag in match["topics"]
                        )
                        for row in job["creators"].values()
                    )
                    next_page = adapter(topic, publish, page_token=pages.get(topic), skip_first=skip_first,
                                        language=job["youtubeSearchLanguage"], page_size=job["youtubePageSize"])
                elif append and platform == "Instagram":
                    instagram_limit = job["instagramLimits"].get(topic, INSTAGRAM_BATCH_SIZE) + INSTAGRAM_BATCH_SIZE
                    known_creators = {row["id"] for row in job["creators"].values() if row["platform"] == "Instagram"}
                    previous_posts = {(row["id"], match["id"]) for row in job["creators"].values()
                                      if row["platform"] == "Instagram" for match in row["matches"]
                                      if topic in match["topics"]}
                    adapter(topic, publish, limit=instagram_limit, known_creators=known_creators)
                    if not any(
                        (row["id"], match["id"]) not in previous_posts
                        for row in job["creators"].values() if row["platform"] == "Instagram"
                        for match in row["matches"] if topic in match["topics"]
                    ):
                        instagram_limit = None
                else:
                    next_page = adapter(topic, publish)
                with LOCK:
                    if platform == "YouTube":
                        job.setdefault("youtubePages", {})[topic] = next_page
                    else:
                        job.setdefault("instagramLimits", {})[topic] = instagram_limit
                    task["status"] = "done"
                    LATEST_ERRORS.pop(platform, None)
            except ProviderError as error:
                issue = {"status": error.code, "message": str(error), "checkedAt": now()}
                with LOCK:
                    task.update(issue)
                    LATEST_ERRORS[platform] = copy.deepcopy(issue)
                if error.code in {"quota", "unconfigured", "credentials"}:
                    unavailable = issue
            except Exception:
                with LOCK:
                    task.update(status="failed", message="Unexpected provider response.")

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(run_lane, ADAPTERS))
    finally:
        with LOCK:
            job.update(status="done", finishedAt=now())
            if append:
                job["addedCreators"] = len(job["creators"]) - previous_count
            if published_page or all(task["status"] == "done" for task in job["tasks"]):
                save_results(store, job)


def health():
    result = {"app": {"status": "healthy", "checkedAt": now()}, "providers": {}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        youtube = pool.submit(check_provider, "YouTube")
        apify = pool.submit(check_provider, "Instagram")
        youtube_status, apify_status = youtube.result(), apify.result()
    with LOCK:
        latest = copy.deepcopy(LATEST_ERRORS)
    for platform, base in [("YouTube", youtube_status), ("Instagram", apify_status)]:
        result["providers"][platform] = {**base, "lastSearchIssue": latest.get(platform)}
    result["providers"]["TikTok"] = {"status": "manual", "message": "Open TikTok in your browser and add matching posts manually."}
    return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Avoid logging contact data, keys, or full request URLs.
        return

    def reply(self, status, content, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, data, status=200):
        self.reply(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def local_request(self):
        host = self.headers.get("Host", "").lower()
        allowed = bool(re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::\d{1,5})?", host))
        origin = self.headers.get("Origin")
        return allowed and (not origin or origin.lower() in {"http://" + host, "https://" + host})

    def write_campaign(self, *, campaign_id=None, legacy=False):
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.send_json({"error": "Send a JSON campaign request."}, 415)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 262144:
                raise ValueError("Campaign request is empty or too large.")
            data = json.loads(self.rfile.read(size))
            if legacy:
                result = {"campaigns": self.server.outreach.import_legacy_templates(data)}
            else:
                result = self.server.outreach.save_campaign(data, campaign_id)
        except (UnicodeError, json.JSONDecodeError):
            self.send_json({"error": "Invalid JSON campaign request."}, 400)
            return
        except ValueError as error:
            self.send_json({"error": str(error)}, 400)
            return
        except sqlite3.Error:
            self.send_json({"error": "Could not save the campaign."}, 503)
            return
        self.send_json(result, 200 if legacy or campaign_id else 201)

    def move_imported_profile(self):
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.send_json({"error": "Send a JSON profile update."}, 415)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 4096:
                raise ValueError("Invalid profile update.")
            data = json.loads(self.rfile.read(size))
            profile_id = creator_id_from(data)
            source = self.server.outreach.require_campaign(data.get("campaignId"))
            destination = self.server.outreach.require_campaign(data.get("destinationCampaignId"))
            if source == destination:
                raise ValueError("Choose a different destination campaign.")
            if not PROFILE_IMPORT_LOCK.acquire(blocking=False):
                self.send_json({"error": "A profile import is running. Try again when it finishes."}, 409)
                return
            try:
                self.server.search_store.move_profile(profile_id, source, destination)
            finally:
                PROFILE_IMPORT_LOCK.release()
        except (ValueError, UnicodeError) as error:
            self.send_json({"error": str(error)}, 400)
            return
        except sqlite3.Error:
            self.send_json({"error": "Could not move the imported profile."}, 503)
            return
        self.send_json({"creatorId": profile_id, "campaignId": destination})

    def gmail_callback(self, query):
        result = "error"
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get("creator_gmail_auth")
            self.server.gmail.finish_connect(query.get("state", [""])[0], query.get("code", [""])[0],
                                             cookie.value if cookie else "")
            result = "connected"
        except (GmailError, ValueError, KeyError, OSError, sqlite3.Error):
            pass
        self.send_response(303)
        self.send_header("Location", "/?gmail=" + result)
        self.send_header("Set-Cookie", "creator_gmail_auth=; Path=/api/gmail; Max-Age=0; HttpOnly; SameSite=Lax")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def gmail_action(self, path):
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.send_json({"error": "Send a JSON Gmail request."}, 415)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 1_048_576:
                raise GmailError("Invalid Gmail request.")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise GmailError("Invalid Gmail request.")
            if path == "/api/gmail/connect":
                url, browser_key = self.server.gmail.connect_url(self.headers.get("Host", ""))
                content = json.dumps({"url": url}).encode()
                self.send_response(200)
                self.send_header("Set-Cookie", "creator_gmail_auth=" + browser_key +
                                 "; Path=/api/gmail; Max-Age=600; HttpOnly; SameSite=Lax")
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(content)
                return
            if path == "/api/gmail/send":
                result = self.server.gmail.send(data.get("id"))
            else:
                creator_id = creator_id_from(data)
                campaign_id = self.server.outreach.require_campaign(data.get("campaignId"))
                campaign = next(record for record in self.server.outreach.campaigns() if record["id"] == campaign_id)
                creator = stored_creator(data.get("creator"), allow_profile_only=True)
                if not creator or creator["platform"] != creator_id.split(":", 1)[0]:
                    raise GmailError("Open a draft for a creator in this campaign.")
                if path == "/api/gmail/draft":
                    result = self.server.gmail.create_draft(campaign, creator, creator["email"],
                                                           data.get("game", ""), data.get("personalNote", ""))
                else:
                    result = self.server.gmail.preview(campaign, creator_id, creator, creator["email"],
                                                      data.get("game", ""), data.get("test", False),
                                                      personal_note=data.get("personalNote", ""))
        except GmailError as error:
            self.send_json({"error": str(error)}, error.status)
            return
        except (ValueError, UnicodeError):
            self.send_json({"error": "Invalid Gmail request."}, 400)
            return
        except sqlite3.Error:
            self.send_json({"error": "Creator Finder could not load or save Gmail state."}, 503)
            return
        self.send_json(result)

    def do_GET(self):
        if not self.local_request():
            self.send_json({"error": "Open Creator Finder from localhost."}, 403)
            return
        target = urlsplit(self.path)
        path = target.path
        campaign_id = None
        if path in {"/api/imported-profiles", "/api/search-state"} or path.startswith("/api/search/"):
            query = parse_qs(target.query, keep_blank_values=True)
            if "campaignId" in query:
                try:
                    campaign_id = self.server.outreach.require_campaign(query["campaignId"][0])
                except ValueError as error:
                    self.send_json({"error": str(error)}, 400)
                    return
                except sqlite3.Error:
                    self.send_json({"error": "Could not load the campaign."}, 503)
                    return
        if path in ASSETS:
            file, content_type = ASSETS[path]
            self.reply(200, (PUBLIC / file).read_bytes(), content_type)
        elif path == "/healthz":
            self.send_json({"status": "healthy"})
        elif path == "/api/gmail/status":
            self.send_json(self.server.gmail.status())
        elif path == "/api/gmail/callback":
            self.gmail_callback(parse_qs(target.query))
        elif path == "/api/health":
            self.send_json(health())
        elif path == "/api/campaigns":
            try:
                self.send_json({"campaigns": self.server.outreach.campaigns()})
            except sqlite3.Error:
                self.send_json({"error": "Could not load the campaigns."}, 503)
        elif path == "/api/outreach-sheet/profiles":
            try:
                self.send_json(outreach_sheet_profiles())
            except ProviderError as error:
                self.send_json({"error": str(error)}, 503)
        elif path == "/api/imported-profiles":
            try:
                self.send_json({"profiles": self.server.search_store.imported_profiles(campaign_id)})
            except sqlite3.Error:
                self.send_json({"error": "Could not load imported profiles."}, 503)
        elif path == "/api/outreach":
            try:
                self.send_json({
                    "statuses": self.server.outreach.all(),
                    "campaignStatuses": self.server.outreach.campaign_statuses(),
                    "ignored": self.server.outreach.ignored(),
                    "offTopic": self.server.outreach.off_topic(),
                    "emails": self.server.outreach.emails(),
                    "creators": self.server.outreach.creators(),
                    "joined": self.server.outreach.joined(),
                })
            except sqlite3.Error:
                self.send_json({"error": "Could not read outreach status from the database."}, 503)
        elif path == "/api/search-state":
            try:
                with LOCK:
                    active = next((job["id"] for job in JOBS.values()
                                   if job["status"] == "running" and job.get("campaignId") == campaign_id), None)
                    latest = self.server.search_store.load(campaign_id)
                if latest and latest["status"] == "running" and latest["id"] != active:
                    latest["status"] = "interrupted"
                self.send_json({"latest": latest, "activeId": active})
            except (sqlite3.Error, ValueError):
                self.send_json({"error": "Could not restore the previous search from the database."}, 503)
        elif path.startswith("/api/search/"):
            with LOCK:
                job = copy.deepcopy(JOBS.get(path.removeprefix("/api/search/")))
            if job is None or job.get("campaignId") != campaign_id:
                self.send_json({"error": "Search expired or the app restarted."}, 404)
            else:
                self.send_json(job_snapshot(job))
        else:
            self.send_json({"error": "Page not found."}, 404)

    def do_POST(self):
        if not self.local_request():
            self.send_json({"error": "Open Creator Finder from localhost."}, 403)
            return
        if self.path in {"/api/gmail/connect", "/api/gmail/draft", "/api/gmail/preview", "/api/gmail/send"}:
            self.gmail_action(self.path)
            return
        if self.path in {"/api/campaigns", "/api/campaigns/import-legacy"}:
            self.write_campaign(legacy=self.path.endswith("/import-legacy"))
            return
        if self.path not in {"/api/search", "/api/search/more", "/api/search-state/import", "/api/imported-profiles"}:
            self.send_json({"error": "Page not found."}, 404)
            return
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.send_json({"error": "Send a JSON request."}, 415)
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            importing = self.path == "/api/search-state/import"
            importing_profiles = self.path == "/api/imported-profiles"
            appending = self.path == "/api/search/more"
            limit = 1024 * 1024 if importing else 32768 if importing_profiles else 4096
            if not 0 < size <= limit:
                raise ValueError("Request is empty or too large.")
            body = json.loads(self.rfile.read(size))
            campaign_id = body.get("campaignId") if isinstance(body, dict) else None
            if not importing or campaign_id is not None:
                self.server.outreach.require_campaign(campaign_id)
            if importing:
                snapshot = archived_search(body)
                if campaign_id is not None:
                    snapshot["campaignId"] = campaign_id
            elif importing_profiles:
                usernames, channels, tiktok, invalid, duplicates = parse_profile_links(body.get("links") if isinstance(body, dict) else None)
                browser_profiles = body.get("browserProfiles", [])
                profile_topic = body.get("profileTopic", "")
                if not isinstance(profile_topic, str) or len(profile_topic) > 100:
                    raise ValueError("The content topic must be 100 characters or fewer.")
                profile_topic = " ".join(profile_topic.split())
                if (not isinstance(browser_profiles, list) or len(browser_profiles) > 50 or
                        any(not isinstance(link, str) or len(link) > 1500 for link in browser_profiles)):
                    raise ValueError("Invalid list of existing profiles.")
            elif appending:
                if not isinstance(body, dict) or any(not isinstance(body.get(key), str) for key in ("searchId", "topic", "platform")):
                    raise ValueError("Choose a topic from the latest search.")
            else:
                topics = parse_topics(body.get("query") if isinstance(body, dict) else None)
        except (ValueError, UnicodeError) as error:
            message = str(error) if type(error) is ValueError else "Invalid search request."
            self.send_json({"error": message}, 400)
            return
        except sqlite3.Error:
            self.send_json({"error": "Could not load the campaign."}, 503)
            return
        if importing_profiles:
            if not PROFILE_IMPORT_LOCK.acquire(blocking=False):
                self.send_json({"error": "A profile import is already running. Try again when it finishes."}, 409)
                return
            try:
                self.send_json(import_profile_links(
                    self.server.search_store, self.server.outreach, usernames, channels, tiktok, invalid, duplicates, browser_profiles,
                    campaign_id=campaign_id, profile_topic=profile_topic,
                ))
            except sqlite3.Error:
                self.send_json({"error": "Could not finish saving imported profiles."}, 503)
            finally:
                PROFILE_IMPORT_LOCK.release()
            return
        if importing:
            try:
                with LOCK:
                    if not any(job["status"] == "running" and job.get("campaignId") == campaign_id for job in JOBS.values()):
                        self.server.search_store.seed(snapshot)
                    latest = self.server.search_store.load(campaign_id)
                self.send_json({"latest": latest})
            except (sqlite3.Error, ValueError):
                self.send_json({"error": "Could not share the browser's previous search."}, 503)
            return
        with LOCK:
            active = next((job for job in JOBS.values() if job["status"] == "running"), None)
            if active:
                result, status = {"error": "A search is already running."}, 409
                if active.get("campaignId") == campaign_id:
                    result["id"] = active["id"]
            else:
                if appending:
                    try:
                        latest = self.server.search_store.load(campaign_id)
                        job = more_provider_job(latest, body["searchId"], body["topic"], body["platform"])
                    except ValueError as error:
                        self.send_json({"error": str(error)}, 400)
                        return
                    except sqlite3.Error:
                        self.send_json({"error": "Could not read the last search from the database."}, 503)
                        return
                else:
                    job = {
                        "id": uuid.uuid4().hex, "status": "running", "startedAt": now(), "topics": topics,
                        "youtubeSearchLanguage": "en", "youtubePageSize": YOUTUBE_PAGE_SIZE, "campaignId": campaign_id,
                        "creators": {}, "tasks": [{"platform": platform, "topic": topic, "status": "queued"}
                                                 for topic in topics for platform in ADAPTERS],
                    }
                while len(JOBS) >= 8:
                    del JOBS[next(iter(JOBS))]
                JOBS[job["id"]] = job
                threading.Thread(target=run_job, args=(job, self.server.search_store), daemon=True).start()
                result, status = {"id": job["id"]}, 202
        self.send_json(result, status)

    def do_PUT(self):
        if not self.local_request():
            self.send_json({"error": "Open Creator Finder from localhost."}, 403)
            return
        if self.path == "/api/imported-profiles/move":
            self.move_imported_profile()
            return
        campaign_path = re.fullmatch(r"/api/campaigns/([a-z0-9-]{1,40})", self.path)
        if campaign_path:
            self.write_campaign(campaign_id=campaign_path[1])
            return
        if self.path not in {"/api/outreach", "/api/outreach/ignore", "/api/outreach/email", "/api/outreach/later",
                             "/api/outreach/joined", "/api/outreach/off-topic"}:
            self.send_json({"error": "Page not found."}, 404)
            return
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self.send_json({"error": "Send a JSON outreach update."}, 415)
            return
        ignore_request = self.path == "/api/outreach/ignore"
        email_request = self.path == "/api/outreach/email"
        later_request = self.path == "/api/outreach/later"
        joined_request = self.path == "/api/outreach/joined"
        off_topic_request = self.path == "/api/outreach/off-topic"
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = 1024 * 1024 if self.path in {"/api/outreach", "/api/outreach/later"} else 16384 if off_topic_request else 4096
            if not 0 < size <= limit:
                raise ValueError("Invalid outreach update.")
            body = json.loads(self.rfile.read(size))
            if email_request:
                creator_id = creator_id_from(body)
                value = body.get("email")
                email = value.strip() if isinstance(value, str) else ""
                if len(email) > 254 or not EMAIL.fullmatch(email):
                    raise ValueError("Enter a valid email address.")
            elif ignore_request:
                update = validate_ignore(body)
            elif off_topic_request:
                creator_id = creator_id_from(body)
                campaign_id = self.server.outreach.require_campaign(body.get("campaignId"))
                creator = stored_creator(body.get("creator"))
                post_key, marked = body.get("postKey"), body.get("marked")
                if (not creator or creator["platform"] != creator_id.split(":", 1)[0] or len(creator["matches"]) != 1
                        or len(creator["matches"][0]["topics"]) != 1 or not isinstance(post_key, str)
                        or not post_key.startswith(creator["platform"] + ":") or len(post_key) > 1600 or type(marked) is not bool):
                    raise ValueError("Choose one post and topic.")
                topic = creator["matches"][0]["topics"][0].lower()
            elif joined_request:
                creator_id = creator_id_from(body)
                campaign_id = self.server.outreach.require_campaign(body.get("campaignId"))
                joined = body.get("joined")
                if type(joined) is not bool:
                    raise ValueError("Choose whether the creator joined the campaign.")
                creator = None
                if joined:
                    item = body.get("creator")
                    if not isinstance(item, dict):
                        raise ValueError("Choose a creator to mark as joined.")
                    platform = creator_id.split(":", 1)[0]
                    name = field(item, "name", 150).strip()
                    profile = provider_url(field(item, "profile", 1500), CREATOR_HOSTS[platform])
                    if not name or item.get("platform") != platform or not profile:
                        raise ValueError("Choose a creator with a valid profile.")
                    creator = {"platform": platform, "name": name, "profile": profile, "handle": field(item, "handle", 100)}
            else:
                creator_id = creator_id_from(body)
                creator = stored_creator(body.get("creator"), allow_profile_only=True)
                if creator and creator["platform"] != creator_id.split(":", 1)[0]:
                    raise ValueError("The creator profile does not match the outreach platform.")
                if later_request:
                    later = body.get("later")
                    if type(later) is not bool or (later and not creator):
                        raise ValueError("Choose a creator to contact later.")
                else:
                    update = validate_update(body)
                    campaign_id = self.server.outreach.require_campaign(body.get("campaignId"))
        except (json.JSONDecodeError, UnicodeError):
            self.send_json({"error": "Invalid JSON outreach update."}, 400)
            return
        except ValueError as error:
            self.send_json({"error": str(error)}, 400)
            return
        except sqlite3.Error:
            self.send_json({"error": "Could not load the campaign."}, 503)
            return
        try:
            if email_request:
                self.server.outreach.set_email(creator_id, email)
                response = {"creatorId": creator_id, "email": email}
            elif ignore_request:
                self.server.outreach.set_ignored(*update)
                response = {"creatorId": update[0], "ignored": update[1]}
            elif off_topic_request:
                self.server.outreach.set_off_topic(campaign_id, post_key, topic, creator, marked)
                response = {"campaignId": campaign_id, "postKey": post_key, "topic": topic, "creator": creator}
            elif joined_request:
                record = self.server.outreach.set_joined(campaign_id, creator_id, joined, creator)
                response = {"record": record}
            elif later_request:
                self.server.outreach.set_later(creator_id, later, creator)
                response = {"creatorId": creator_id, "later": later, "creator": creator}
            else:
                status = self.server.outreach.update(*update, creator, campaign_id=campaign_id)
                response = {"creatorId": creator_id, "campaignId": campaign_id, "status": status, "creator": creator}
        except sqlite3.Error:
            message = "Could not save the business email." if email_request else "Could not save outreach status to the database."
            self.send_json({"error": message}, 503)
            return
        self.send_json(response)


if __name__ == "__main__":
    host = os.getenv("APP_HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8080"))
    database = os.getenv("OUTREACH_DB_PATH") or Path(__file__).resolve().parent / ".data" / "outreach.sqlite3"
    server = ThreadingHTTPServer((host, port), Handler)
    server.outreach = OutreachStore(database)
    server.gmail = GmailOutreach(database)
    server.search_store = SearchStore(Path(database).with_name("search.sqlite3"))
    print(f"Creator Finder ready on http://localhost:{port}", flush=True)
    server.serve_forever()
