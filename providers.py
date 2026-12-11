"""Network adapters for creator discovery. Credentials stay on the server."""

import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

YOUTUBE = "https://www.googleapis.com/youtube/v3"
APIFY = "https://api.apify.com/v2"
SHEET_RESPONSE_LIMIT = 8 * 1024 * 1024
INSTAGRAM_BATCH_SIZE = 5
YOUTUBE_PAGE_SIZE = 50
LEGACY_YOUTUBE_PAGE_SIZE = 10
EMAIL = re.compile(r"[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
BUSINESS = re.compile(r"\b(business|inquir(?:y|ies)|collab(?:s|oration[s]?)?|partnerships?|sponsor(?:s|ship[s]?)?|bookings?|work with me|management|press|pr)\b", re.I)
VIDEO_BUSINESS = re.compile(
    r"^[^\w]*(?:for\s+)?(?:business(?:\s+(?:inquir(?:y|ies)|contact|email|enquiries))?"
    r"|sponsorship(?:\s+inquiries)?|(?:paid\s+)?collab(?:s|orations?)?"
    r"|(?:(?:e-?)?mail|contact|courriel)\s+pro(?:fessionnel(?:le)?)?)\b\s*(?:[:：–—-]\s*)?$",
    re.I,
)
HANDLE = re.compile(r"[A-Za-z0-9_.]+")
IDENTIFIER = re.compile(r"[A-Za-z0-9_-]+")
YOUTUBE_CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")


class RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


HTTP = build_opener(RejectRedirect())


class ProviderError(Exception):
    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.code = code


def outreach_sheet_profiles():
    sheet_id = os.getenv("OUTREACH_SHEET_ID", "").strip()
    gid = os.getenv("OUTREACH_SHEET_GID", "0").strip() or "0"
    if not sheet_id:
        return {"configured": False}
    if not re.fullmatch(r"[A-Za-z0-9_-]+", sheet_id) or not re.fullmatch(r"[0-9]{1,16}", gid):
        raise ProviderError("Check the outreach spreadsheet ID and tab settings.")
    sheet_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}"
    params = {"gid": gid, "range": "A:C", "headers": 1, "tqx": "out:json", "tq": "select A,B,C"}
    try:
        with HTTP.open(Request(sheet_url + "/gviz/tq?" + urlencode(params)), timeout=12) as response:
            if response.headers.get_content_type() not in {"application/javascript", "text/javascript"}:
                raise ValueError("Unexpected response type")
            payload = response.read(SHEET_RESPONSE_LIMIT + 1)
        if len(payload) > SHEET_RESPONSE_LIMIT:
            raise ValueError("Outreach sheet response exceeds the size limit")
        wrapped = re.fullmatch(
            r"\s*(?:/\*O_o\*/\s*)?google\.visualization\.Query\.setResponse\((.*)\);?\s*",
            payload.decode(), re.S,
        )
        data = json.loads(wrapped[1]) if wrapped else {}
        table = data.get("table", {})
        if data.get("status") != "ok" or [col["label"].strip() for col in table["cols"]] != [
            "Name / Username", "Social Links", "Email",
        ]:
            raise ValueError("Outreach sheet column could not be verified")
        links = {}
        handles = set()
        email_hashes = set()
        for row in table["rows"]:
            name, social, emails = (str((cell or {}).get("v") or "") for cell in row["c"])
            username = name.strip().lower().removeprefix("@")
            handle_is_confirmed = name.strip().startswith("@")
            for link in re.findall(
                r"(?<![\w./@:-])(?:https?://)?(?:(?:www|m)\.)?"
                r"(?:youtube\.com|youtu\.be|instagram\.com|tiktok\.com)/[^\s,;<>()[\]\x22\x27#]+",
                social, re.I,
            ):
                try:
                    url = urlsplit(link if "://" in link else "https://" + link)
                except ValueError:
                    continue
                path = url.path.rstrip("/")
                video = parse_qs(url.query).get("v", [""])[0] if path == "/watch" else ""
                suffix = "?" + urlencode({"v": video}) if IDENTIFIER.fullmatch(video) else ""
                links.setdefault(f"https://{url.netloc}{path}{suffix}", None)
                first_segment = unquote(path).strip("/").split("/")[0].lower()
                if first_segment == "@" + username or (
                    url.hostname in {"instagram.com", "m.instagram.com", "www.instagram.com"}
                    and first_segment == username
                ):
                    handle_is_confirmed = True
            if handle_is_confirmed and HANDLE.fullmatch(username):
                handles.add(username)
            for email in EMAIL.findall(emails):
                email_hashes.add(hashlib.sha256(email.lower().encode()).hexdigest())
        if table["rows"] and not (links or handles or email_hashes):
            raise ValueError("Outreach sheet rows contained no usable identifiers")
        return {"links": list(links), "handles": sorted(handles), "emailHashes": sorted(email_hashes),
                "sheetUrl": sheet_url + "/edit?" + urlencode({"gid": gid})}
    except (URLError, TimeoutError, OSError, ValueError, TypeError, KeyError, AttributeError):
        raise ProviderError("Could not check the outreach spreadsheet.") from None


def request_json(base, path, params=None, token=None, payload=None, timeout=15):
    url = base + path + ("?" + urlencode(params) if params else "")
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, headers=headers, data=None if payload is None else json.dumps(payload).encode())
    try:
        with HTTP.open(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        try:
            detail = json.loads(error.read(65536)).get("error", {})
            reasons = " ".join(str(item.get("reason", "")) for item in detail.get("errors", []))
            reason = (str(detail.get("type", "")) + " " + str(detail.get("message", "")) + " " + reasons).lower()
        except (ValueError, TypeError, AttributeError):
            reason = ""
        if base == APIFY and "max-total-charge-usd-below-minimum" in reason:
            minimum = re.search(r"minimum of (\$[0-9]+(?:\.[0-9]{2})?)", reason)
            message = f"Apify requires a per-run cap of at least {minimum[1]} for this scraper." if minimum else "The per-run cap is below this Apify scraper’s minimum."
            raise ProviderError(message) from None
        if error.code == 402 or any(word in reason for word in ("quota", "usage-limit", "usage limit", "hard limit", "insufficient credit")):
            raise ProviderError("Quota or usage credits exhausted.", "quota") from None
        if error.code in (401, 403) or "api key" in reason:
            raise ProviderError("Credential rejected or access restricted.", "credentials") from None
        if error.code == 429:
            raise ProviderError("Provider rate limited the request. Try again later.", "rate_limit") from None
        raise ProviderError(f"Provider returned HTTP {error.code}.") from None
    except (URLError, TimeoutError):
        raise ProviderError("Provider could not be reached or timed out.", "timeout") from None
    except (ValueError, UnicodeError):
        raise ProviderError("Provider returned an unreadable response.") from None


def credential(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise ProviderError(f"Add {name} to enable this provider.", "unconfigured")
    return value


def business_email(text):
    lines = str(text or "").splitlines()
    for index, line in enumerate(lines):
        match = EMAIL.search(line)
        if match and (BUSINESS.search(line) or (index and BUSINESS.search(lines[index - 1]) and not EMAIL.search(lines[index - 1]))):
            return match.group()
    return ""


def video_business_email(description):
    previous = ""
    for raw_line in text(description, 6000).splitlines():
        line = raw_line.strip()
        match = EMAIL.search(line)
        if match and (VIDEO_BUSINESS.fullmatch(line[:match.start()]) or
                      (match.start() == 0 and VIDEO_BUSINESS.fullmatch(previous))):
            return match.group()
        previous = line
    return ""


def provider_url(value, hosts):
    try:
        url = urlsplit(value or "")
        if url.scheme == "https" and url.netloc.lower() in hosts:
            return value
    except (ValueError, AttributeError):
        pass
    return ""


def text(value, limit):
    return str(value or "").strip()[:limit]


def audience_count(value):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,16}", value):
        value = int(value)
    return value if type(value) is int and 0 <= value <= 9_007_199_254_740_991 else None


def make_row(platform, account_id, handle, name, profile, topic, post_id, post_url, title, published, *, email="", source="", dm=""):
    return {
        "id": f"{platform}:{account_id}", "platform": platform, "handle": handle,
        "name": text(name, 150) or handle, "profile": profile, "email": email, "emailSource": source, "emailSourceUrl": "",
        "dm": dm, "contactCheck": "", "matches": [{
            "id": str(post_id), "url": post_url, "title": text(title, 350) or "View matching content",
            "published": text(published, 40), "topics": [topic],
        }],
    }


def enrich_youtube_profile(row, profile):
    statistics = profile.get("statistics") or {}
    if not statistics.get("hiddenSubscriberCount"):
        row["audienceCount"] = audience_count(statistics.get("subscriberCount"))
    details = profile.get("snippet", {})
    row["handle"] = text(details.get("customUrl"), 100) or row["handle"]
    row["name"] = text(details.get("title"), 150) or row["name"]
    row["email"] = business_email(details.get("description"))
    if row["email"]:
        row["emailSource"] = "YouTube channel description"


def youtube_profiles(paths):
    key = credential("YOUTUBE_API_KEY")
    ids = [path for path in paths if path.startswith("/channel/")]
    requests = [("id", ids)] if ids else []
    requests.extend(("forHandle" if path.startswith("/@") else "forUsername", [path])
                    for path in paths if path not in ids)

    def fetch_channels(request):
        parameter, requested = request
        values = [path.rsplit("/", 1)[1] for path in requested]
        try:
            response = request_json(YOUTUBE, "/channels", {
                "key": key, "part": "snippet,statistics", parameter: ",".join(values),
                "fields": "items(id,snippet(title,customUrl,description),statistics(subscriberCount,hiddenSubscriberCount))",
                "maxResults": len(requested),
            }, timeout=8)
        except ProviderError as error:
            return {}, str(error)
        items = [item for item in response.get("items", []) if YOUTUBE_CHANNEL_ID.fullmatch(item.get("id", ""))]
        if parameter == "id":
            return {"/channel/" + item["id"]: item for item in items}, ""
        return ({requested[0]: items[0]} if items else {}), ""

    profiles = {}
    issues = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for matches, issue in pool.map(fetch_channels, requests):
            profiles.update(matches)
            if issue:
                issues[issue] = None
    return profiles, " ".join(issues)


def youtube_search(topic, publish, *, page_token=None, skip_first=False, language="en", page_size=YOUTUBE_PAGE_SIZE):
    key = credential("YOUTUBE_API_KEY")
    params = {"key": key, "part": "snippet", "type": "video", "q": topic, "maxResults": page_size}
    if language:
        params["relevanceLanguage"] = language
    if page_token:
        params["pageToken"] = page_token
    raw = request_json(YOUTUBE, "/search", params)
    if skip_first:
        if not raw.get("nextPageToken"):
            return None
        raw = request_json(YOUTUBE, "/search", {**params, "pageToken": raw["nextPageToken"]})
    next_page = raw.get("nextPageToken") or None
    rows = []
    for item in raw.get("items", []):
        snippet = item.get("snippet", {})
        author = snippet.get("channelId", "")
        video = item.get("id", {}).get("videoId", "")
        if not IDENTIFIER.fullmatch(author) or not IDENTIFIER.fullmatch(video):
            continue
        profile = "https://www.youtube.com/channel/" + author
        row = make_row("YouTube", author, "", snippet.get("channelTitle"), profile, topic, video,
                       "https://www.youtube.com/watch?v=" + video, snippet.get("title"), snippet.get("publishedAt"))
        row["contactCheck"] = profile + "/about"
        rows.append(row)
    if not rows:
        return next_page
    publish(rows)
    channels = request_json(YOUTUBE, "/channels", {
        "key": key, "part": "snippet,statistics",
        "id": ",".join(dict.fromkeys(row["id"].split(":", 1)[1] for row in rows)),
        "fields": "items(id,snippet(customUrl,description),statistics(subscriberCount,hiddenSubscriberCount))",
    })
    profiles = {item.get("id"): item for item in channels.get("items", [])}
    for row in rows:
        enrich_youtube_profile(row, profiles.get(row["id"].split(":", 1)[1], {}))
    publish(rows)

    video_ids = dict.fromkeys(row["matches"][0]["id"] for row in rows)
    details = request_json(YOUTUBE, "/videos", {
        "key": key, "part": "snippet", "id": ",".join(video_ids),
        "fields": "items(id,snippet(channelId,description,defaultAudioLanguage))",
    })
    snippets = {item.get("id"): item.get("snippet", {}) for item in details.get("items", [])}
    contacts = {}
    for row in rows:
        channel_id = row["id"].split(":", 1)[1]
        match = row["matches"][0]
        snippet = snippets.get(match["id"], {})
        if snippet.get("channelId") != channel_id:
            continue
        audio = text(snippet.get("defaultAudioLanguage"), 40)
        if re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", audio):
            match["audioLanguage"] = audio
        if not row["email"] and channel_id not in contacts:
            email = video_business_email(snippet.get("description"))
            if email:
                contacts[channel_id] = (email, match["url"])
    for row in rows:
        contact = contacts.get(row["id"].split(":", 1)[1])
        if contact and not row["email"]:
            row["email"], row["emailSourceUrl"] = contact
            row["emailSource"] = "YouTube video description"
    publish(rows)
    return next_page


def actor_rows(actor, payload, limit):
    token = credential("APIFY_TOKEN")
    options = {"timeout": 80, "maxItems": limit, "maxTotalChargeUsd": "0.15"}
    run = request_json(APIFY, f"/acts/{actor}/runs", options, token, payload).get("data", {})
    run_id = run.get("id", "")
    if not IDENTIFIER.fullmatch(run_id):
        raise ProviderError("Apify did not return a run ID.")
    deadline = time.monotonic() + 100
    while run.get("status") in {"READY", "RUNNING", "ABORTING", "TIMING-OUT"} and time.monotonic() < deadline:
        run = request_json(APIFY, "/actor-runs/" + run_id, {"waitForFinish": 8}, token, timeout=13).get("data", {})
    if run.get("status") not in {"SUCCEEDED", "TIMED-OUT", "ABORTED", "FAILED"}:
        raise ProviderError("Apify run timed out.", "timeout")
    dataset = run.get("defaultDatasetId", "")
    data = request_json(APIFY, f"/datasets/{dataset}/items", {"limit": limit, "clean": "true"}, token) if IDENTIFIER.fullmatch(dataset) else []
    if not data and run.get("status") != "SUCCEEDED":
        raise ProviderError("Apify run " + run.get("status", "").lower().replace("-", " ") + ".", "timeout" if run.get("status") == "TIMED-OUT" else "failed")
    normalized = [row for row in data if isinstance(row, dict) and not row.get("error")]
    if data and not normalized and any(row.get("error") for row in data if isinstance(row, dict)):
        raise ProviderError("The Apify scraper could not retrieve results.")
    return normalized, run.get("status") == "SUCCEEDED"


def instagram_profiles(usernames):
    profiles, completed = actor_rows("apify~instagram-profile-scraper", {"usernames": usernames}, len(usernames))
    by_name = {}
    for profile in profiles:
        username = text(profile.get("username"), 100).lower()
        if username:
            by_name[username] = profile
    return by_name, completed


def enrich_instagram_profile(row, profile):
    row["audienceCount"] = audience_count(profile.get("followersCount"))
    explicit = next((value.strip() for key in ("businessEmail", "publicEmail", "public_email")
                     if isinstance(value := profile.get(key), str) and EMAIL.fullmatch(value.strip())), "")
    row["email"] = explicit or business_email(profile.get("biography"))
    row["emailSource"] = ("Instagram business contact" if explicit else "Instagram profile bio") if row["email"] else ""
    row["name"] = text(profile.get("fullName"), 150) or row["name"]


def instagram_search(topic, publish, *, limit=INSTAGRAM_BATCH_SIZE, known_creators=()):
    rows = []
    errors = []
    for content_type in ("posts", "reels"):
        try:
            items, completed = actor_rows("apify~instagram-hashtag-scraper", {
                "hashtags": [topic], "keywordSearch": True, "resultsType": content_type, "resultsLimit": limit,
            }, limit)
            previous = len(rows)
            for item in items:
                owner = item.get("owner") or {}
                handle = item.get("ownerUsername") or owner.get("username") or ""
                url = provider_url(item.get("url"), {"www.instagram.com", "instagram.com"})
                if not HANDLE.fullmatch(handle) or not url:
                    continue
                rows.append(make_row("Instagram", handle.lower(), "@" + handle, item.get("ownerFullName"),
                                     "https://www.instagram.com/" + handle + "/", topic, item.get("shortCode") or url,
                                     url, item.get("caption"), item.get("timestamp"), dm="https://ig.me/m/" + quote(handle)))
            publish(rows)
            if items and len(rows) == previous:
                raise ProviderError(f"Instagram {content_type} did not include usable creator links.")
            if not completed:
                raise ProviderError(f"Instagram {content_type} run stopped early.")
        except ProviderError as error:
            if error.code in {"unconfigured", "credentials", "quota"}:
                raise
            errors.append(error)
    usernames = list(dict.fromkeys(row["handle"][1:] for row in rows if row["id"] not in known_creators))
    if usernames:
        by_name, completed = instagram_profiles(usernames)
        for row in rows:
            profile = by_name.get(row["handle"][1:].lower(), {})
            enrich_instagram_profile(row, profile)
        publish(rows)
        if not completed:
            errors.append(ProviderError("Instagram profile lookup stopped early."))
    if errors:
        raise errors[0]


def check_provider(platform):
    checked = datetime.now(timezone.utc).isoformat()
    try:
        if platform == "YouTube":
            request_json(YOUTUBE, "/videos", {"key": credential("YOUTUBE_API_KEY"), "part": "id", "chart": "mostPopular", "maxResults": 1})
        else:
            request_json(APIFY, "/users/me", token=credential("APIFY_TOKEN"))
        return {"status": "connected", "message": "Credential accepted.", "checkedAt": checked}
    except ProviderError as error:
        return {"status": error.code, "message": str(error), "checkedAt": checked}


ADAPTERS = {"YouTube": youtube_search, "Instagram": instagram_search}
