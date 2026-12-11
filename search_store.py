"""Store the latest search and imported profiles in SQLite."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path


class SearchStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS latest_search (
                    slot INTEGER PRIMARY KEY CHECK (slot = 1),
                    snapshot TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS imported_profiles (
                    id TEXT PRIMARY KEY,
                    profile TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS campaign_searches (
                    campaign_id TEXT PRIMARY KEY, snapshot TEXT NOT NULL
                )
            """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS campaign_imported_profiles (
                    campaign_id TEXT NOT NULL, id TEXT NOT NULL, profile TEXT NOT NULL,
                    PRIMARY KEY (campaign_id, id)
                )
            """)

    def imported_profiles(self, campaign_id=None):
        with closing(sqlite3.connect(self.path)) as connection:
            if campaign_id is None:
                rows = connection.execute("SELECT profile FROM imported_profiles ORDER BY rowid DESC")
            else:
                rows = connection.execute(
                    "SELECT profile FROM campaign_imported_profiles WHERE campaign_id = ? ORDER BY rowid DESC", (campaign_id,))
            return [json.loads(row[0]) for row in rows]

    def save_profiles(self, profiles, *, update=False, campaign_id=None):
        conflict = "DO UPDATE SET profile = excluded.profile" if update else "DO NOTHING"
        with closing(sqlite3.connect(self.path)) as connection, connection:
            values = [(profile["id"], json.dumps(profile, ensure_ascii=False)) for profile in profiles]
            if campaign_id is None:
                cursor = connection.executemany("INSERT INTO imported_profiles VALUES (?, ?) ON CONFLICT(id) " + conflict, values)
            else:
                cursor = connection.executemany(
                    "INSERT INTO campaign_imported_profiles VALUES (?, ?, ?) ON CONFLICT(campaign_id, id) " + conflict,
                    [(campaign_id, *value) for value in values],
                )
            return cursor.rowcount

    def move_profile(self, profile_id, source, destination):
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            source_exists = connection.execute(
                "SELECT 1 FROM campaign_imported_profiles WHERE campaign_id = ? AND id = ?", (source, profile_id)
            ).fetchone()
            destination_exists = connection.execute(
                "SELECT 1 FROM campaign_imported_profiles WHERE campaign_id = ? AND id = ?", (destination, profile_id)
            ).fetchone()
            if not source_exists:
                if destination_exists:
                    return
                raise ValueError("This imported profile is no longer in the source campaign.")
            if destination_exists:
                raise ValueError("This profile is already imported in the destination campaign.")
            connection.execute(
                "UPDATE campaign_imported_profiles SET campaign_id = ? WHERE campaign_id = ? AND id = ?",
                (destination, source, profile_id),
            )

    def load(self, campaign_id=None):
        with closing(sqlite3.connect(self.path)) as connection:
            if campaign_id is None:
                row = connection.execute("SELECT snapshot FROM latest_search WHERE slot = 1").fetchone()
            else:
                row = connection.execute("SELECT snapshot FROM campaign_searches WHERE campaign_id = ?", (campaign_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, snapshot):
        campaign_id = snapshot.get("campaignId")
        if campaign_id is not None:
            with closing(sqlite3.connect(self.path)) as connection, connection:
                connection.execute("""
                    INSERT INTO campaign_searches VALUES (?, ?)
                    ON CONFLICT(campaign_id) DO UPDATE SET snapshot = excluded.snapshot
                """, (campaign_id, json.dumps(snapshot, ensure_ascii=False)))
            return
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "INSERT INTO latest_search VALUES (1, ?) ON CONFLICT(slot) DO UPDATE SET snapshot = excluded.snapshot",
                (json.dumps(snapshot, ensure_ascii=False),),
            )

    def seed(self, snapshot):
        campaign_id = snapshot.get("campaignId")
        if campaign_id is not None:
            with closing(sqlite3.connect(self.path)) as connection, connection:
                connection.execute("INSERT INTO campaign_searches VALUES (?, ?) ON CONFLICT(campaign_id) DO NOTHING",
                                   (campaign_id, json.dumps(snapshot, ensure_ascii=False)))
            return
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute(
                "INSERT INTO latest_search VALUES (1, ?) ON CONFLICT(slot) DO NOTHING",
                (json.dumps(snapshot, ensure_ascii=False),),
            )
