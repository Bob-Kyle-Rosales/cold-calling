"""Persistent, per-creator outreach status and exclusions."""

import json
import re
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


CHANNELS = {"email", "dm"}
BUILTIN_CAMPAIGNS = json.loads(Path(__file__).with_name("campaign_defaults.json").read_text(encoding="utf-8"))
TEMPLATE_LIMITS = {"subject": 180, "email": 6000, "dm": 4000}


def campaign_fields(data):
    if not isinstance(data, dict):
        raise ValueError("Enter a campaign name and templates.")
    name, games, templates = data.get("name"), data.get("games"), data.get("templates")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValueError("Enter a campaign name up to 100 characters.")
    if (not isinstance(games, list) or len(games) > 5 or
            any(not isinstance(game, str) or not 1 <= len(game.strip()) <= 100 or "," in game for game in games)):
        raise ValueError("Enter up to five default games, each up to 100 characters.")
    if not isinstance(templates, dict) or any(
        not isinstance(templates.get(key), str) or len(templates[key]) > limit for key, limit in TEMPLATE_LIMITS.items()
    ):
        raise ValueError("Check the length of the email subject, email body, and DM template.")
    unique = {}
    for game in games:
        unique.setdefault(game.strip().casefold(), game.strip())
    return {"name": name.strip(), "games": list(unique.values()), "templates": {key: templates[key] for key in TEMPLATE_LIMITS}}


def creator_id_from(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid outreach update.")
    creator_id = data.get("creatorId")
    if not isinstance(creator_id, str) or not re.fullmatch(r"(YouTube|TikTok|Instagram):[^\s\x00-\x1f\x7f]{1,320}", creator_id):
        raise ValueError("Invalid creator profile.")
    return creator_id


def validate_update(data):
    creator_id = creator_id_from(data)
    channel, marked = data.get("channel"), data.get("marked")
    if not isinstance(channel, str) or channel not in CHANNELS or type(marked) is not bool:
        raise ValueError("Choose an outreach channel and status.")
    if channel == "dm" and creator_id.startswith("YouTube:"):
        raise ValueError("Direct messages are available for TikTok and Instagram.")
    return creator_id, channel, marked


def validate_ignore(data):
    creator_id = creator_id_from(data)
    ignored = data.get("ignored")
    if type(ignored) is not bool:
        raise ValueError("Choose whether to ignore or restore the creator.")
    name = data.get("name", "")
    if not isinstance(name, str) or len(name) > 150:
        raise ValueError("Invalid creator name.")
    return creator_id, ignored, name


class OutreachStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS outreach_status (
                    creator_id TEXT NOT NULL,
                    channel TEXT NOT NULL CHECK (channel IN ('email', 'dm')),
                    marked_at TEXT NOT NULL,
                    PRIMARY KEY (creator_id, channel)
                )
            """)
            connection.execute("CREATE TABLE IF NOT EXISTS ignored_creators (creator_id TEXT NOT NULL PRIMARY KEY, name TEXT NOT NULL)")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS off_topic_matches (
                    campaign_id TEXT NOT NULL, post_key TEXT NOT NULL, topic TEXT NOT NULL, creator TEXT NOT NULL,
                    PRIMARY KEY (campaign_id, post_key, topic)
                )
            """)
            connection.execute("CREATE TABLE IF NOT EXISTS creator_emails (creator_id TEXT NOT NULL PRIMARY KEY, email TEXT NOT NULL)")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS outreach_creators (
                    creator_id TEXT NOT NULL PRIMARY KEY,
                    snapshot TEXT NOT NULL,
                    contact_later INTEGER NOT NULL DEFAULT 0
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS campaigns (
                    id TEXT PRIMARY KEY, name_key TEXT NOT NULL UNIQUE, config TEXT NOT NULL, revision INTEGER NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS campaign_outreach (
                    campaign_id TEXT NOT NULL, creator_id TEXT NOT NULL,
                    channel TEXT NOT NULL CHECK (channel IN ('email', 'dm')), marked_at TEXT NOT NULL,
                    PRIMARY KEY (campaign_id, creator_id, channel)
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS campaign_joins (
                    campaign_id TEXT NOT NULL, creator_id TEXT NOT NULL,
                    creator TEXT NOT NULL, joined_at TEXT NOT NULL,
                    PRIMARY KEY (campaign_id, creator_id)
                )
            """)
            for builtin in BUILTIN_CAMPAIGNS:
                existing = connection.execute("SELECT 1 FROM campaigns WHERE id = ?", (builtin["id"],)).fetchone()
                if not existing:
                    connection.execute("INSERT INTO campaigns VALUES (?, ?, ?, 0)",
                                       (builtin["id"], builtin["name"].casefold(), json.dumps(campaign_fields(builtin))))

    def campaigns(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return [{"id": campaign_id, "revision": revision, **json.loads(config)}
                    for campaign_id, config, revision in connection.execute("SELECT id, config, revision FROM campaigns ORDER BY rowid")]

    def save_campaign(self, data, campaign_id=None):
        config = campaign_fields(data)
        name_key = config["name"].casefold()
        try:
            with closing(sqlite3.connect(self.path)) as connection, connection:
                if campaign_id is None:
                    campaign_id, revision = uuid.uuid4().hex, 1
                    connection.execute("INSERT INTO campaigns VALUES (?, ?, ?, ?)",
                                       (campaign_id, name_key, json.dumps(config), revision))
                else:
                    expected = data.get("revision")
                    if type(expected) is not int or expected < 0:
                        raise ValueError("Reload the campaign before editing.")
                    changed = connection.execute("""
                        UPDATE campaigns SET name_key = ?, config = ?, revision = revision + 1 WHERE id = ? AND revision = ?
                    """, (name_key, json.dumps(config), campaign_id, expected))
                    if not changed.rowcount:
                        raise ValueError("This campaign changed. Close and reopen Campaigns before editing.")
                    revision = expected + 1
        except sqlite3.IntegrityError:
            raise ValueError("A campaign with that name already exists.") from None
        return {"id": campaign_id, "revision": revision, **config}

    def import_legacy_templates(self, overrides):
        if not isinstance(overrides, dict):
            raise ValueError("Invalid saved campaign templates.")
        with closing(sqlite3.connect(self.path)) as connection, connection:
            for builtin in BUILTIN_CAMPAIGNS:
                edits = overrides.get(builtin["id"])
                if not isinstance(edits, dict):
                    continue
                templates = {**builtin["templates"], **{key: edits[key] for key in TEMPLATE_LIMITS if key in edits}}
                config = campaign_fields({**builtin, "templates": templates})
                if config["templates"] != builtin["templates"]:
                    connection.execute("UPDATE campaigns SET config = ?, revision = 1 WHERE id = ? AND revision = 0",
                                       (json.dumps(config), builtin["id"]))
        return self.campaigns()

    def require_campaign(self, campaign_id):
        with closing(sqlite3.connect(self.path)) as connection:
            if not isinstance(campaign_id, str) or not connection.execute(
                "SELECT 1 FROM campaigns WHERE id = ?", (campaign_id,)
            ).fetchone():
                raise ValueError("Choose a saved campaign.")
        return campaign_id

    def all(self, campaign_id=None):
        with closing(sqlite3.connect(self.path)) as connection:
            rows = (connection.execute("SELECT creator_id, channel, marked_at FROM outreach_status") if campaign_id is None else
                    connection.execute("SELECT creator_id, channel, marked_at FROM campaign_outreach WHERE campaign_id = ?", (campaign_id,)))
            result = {}
            for creator, channel, marked_at in rows:
                result.setdefault(creator, {})[channel] = marked_at
            return result

    def campaign_statuses(self):
        with closing(sqlite3.connect(self.path)) as connection:
            result = {}
            for campaign, creator, channel, marked_at in connection.execute(
                "SELECT campaign_id, creator_id, channel, marked_at FROM campaign_outreach"
            ):
                result.setdefault(campaign, {}).setdefault(creator, {})[channel] = marked_at
            return result

    def ignored(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return dict(connection.execute("SELECT creator_id, name FROM ignored_creators"))

    def off_topic(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return [{"campaignId": campaign, "postKey": key, "topic": topic, "creator": json.loads(creator)}
                    for campaign, key, topic, creator in connection.execute(
                        "SELECT campaign_id, post_key, topic, creator FROM off_topic_matches ORDER BY rowid DESC")]

    def set_off_topic(self, campaign_id, post_key, topic, creator, marked):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            if marked:
                connection.execute("""
                    INSERT INTO off_topic_matches VALUES (?, ?, ?, ?)
                    ON CONFLICT(campaign_id, post_key, topic) DO UPDATE SET creator = excluded.creator
                """, (campaign_id, post_key, topic, json.dumps(creator)))
            else:
                connection.execute("DELETE FROM off_topic_matches WHERE campaign_id = ? AND post_key = ? AND topic = ?",
                                   (campaign_id, post_key, topic))

    def joined(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return [self.join_record(*row) for row in connection.execute("""
                SELECT campaign_id, creator_id, creator, joined_at FROM campaign_joins
                ORDER BY joined_at DESC, campaign_id, creator_id
            """)]

    @staticmethod
    def join_record(campaign_id, creator_id, creator, joined_at):
        return {"campaignId": campaign_id, "creatorId": creator_id,
                "creator": json.loads(creator), "joinedAt": joined_at}

    def set_joined(self, campaign_id, creator_id, joined, creator):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            if not joined:
                connection.execute("DELETE FROM campaign_joins WHERE campaign_id = ? AND creator_id = ?",
                                   (campaign_id, creator_id))
                return None
            connection.execute("""
                INSERT INTO campaign_joins (campaign_id, creator_id, creator, joined_at) VALUES (?, ?, ?, ?)
                ON CONFLICT(campaign_id, creator_id) DO UPDATE SET creator = excluded.creator
            """, (campaign_id, creator_id, json.dumps(creator), datetime.now(timezone.utc).isoformat()))
            row = connection.execute("""
                SELECT creator, joined_at FROM campaign_joins WHERE campaign_id = ? AND creator_id = ?
            """, (campaign_id, creator_id)).fetchone()
            return self.join_record(campaign_id, creator_id, *row)

    def emails(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return dict(connection.execute("SELECT creator_id, email FROM creator_emails"))

    def set_email(self, creator_id, email):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "INSERT INTO creator_emails VALUES (?, ?) ON CONFLICT(creator_id) DO UPDATE SET email = excluded.email",
                (creator_id, email),
            )

    def set_ignored(self, creator_id, ignored, name):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            if ignored:
                connection.execute("INSERT OR IGNORE INTO ignored_creators VALUES (?, ?)", (creator_id, name))
            else:
                connection.execute("DELETE FROM ignored_creators WHERE creator_id = ?", (creator_id,))

    def creators(self):
        with closing(sqlite3.connect(self.path)) as connection:
            return {
                creator_id: {"creator": json.loads(snapshot), "later": bool(later)}
                for creator_id, snapshot, later in connection.execute(
                    "SELECT creator_id, snapshot, contact_later FROM outreach_creators"
                )
            }

    def set_later(self, creator_id, later, creator):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            if later:
                connection.execute("""
                    INSERT INTO outreach_creators (creator_id, snapshot, contact_later) VALUES (?, ?, 1)
                    ON CONFLICT(creator_id) DO UPDATE SET snapshot = excluded.snapshot, contact_later = 1
                """, (creator_id, json.dumps(creator)))
            else:
                connection.execute("UPDATE outreach_creators SET contact_later = 0 WHERE creator_id = ?", (creator_id,))
                self.remove_unused_creator(connection, creator_id)

    def remove_unused_creator(self, connection, creator_id):
        connection.execute("""
            DELETE FROM outreach_creators WHERE creator_id = ? AND contact_later = 0
            AND NOT EXISTS (SELECT 1 FROM outreach_status WHERE creator_id = ?)
            AND NOT EXISTS (SELECT 1 FROM campaign_outreach WHERE creator_id = ?)
        """, (creator_id, creator_id, creator_id))

    def update(self, creator_id, channel, marked, creator=None, *, campaign_id=None):
        table = "outreach_status" if campaign_id is None else "campaign_outreach"
        scope = ("creator_id = ?", (creator_id,)) if campaign_id is None else (
            "campaign_id = ? AND creator_id = ?", (campaign_id, creator_id))
        where, args = scope
        with closing(sqlite3.connect(self.path)) as connection, connection:
            if marked:
                columns = "creator_id, channel, marked_at" if campaign_id is None else "campaign_id, creator_id, channel, marked_at"
                connection.execute(
                    f"INSERT INTO {table} ({columns}) VALUES ({', '.join(['?'] * (len(args) + 2))}) ON CONFLICT DO NOTHING",
                    (*args, channel, datetime.now(timezone.utc).isoformat()),
                )
                if creator:
                    connection.execute("""
                        INSERT INTO outreach_creators (creator_id, snapshot) VALUES (?, ?)
                        ON CONFLICT(creator_id) DO UPDATE SET snapshot = excluded.snapshot
                    """, (creator_id, json.dumps(creator)))
            else:
                connection.execute(f"DELETE FROM {table} WHERE {where} AND channel = ?", (*args, channel))
                self.remove_unused_creator(connection, creator_id)
            return dict(connection.execute(
                f"SELECT channel, marked_at FROM {table} WHERE {where}", args,
            ))
