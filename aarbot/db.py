"""SQLite storage.

Calls are synchronous on purpose: every query is a tiny local operation, and
having no ``await`` inside a method means two interactions can never interleave
halfway through a check-then-write.
"""

import json
import sqlite3
from collections.abc import Sequence
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

from .ratings import CATEGORIES, MAX_RATING, MIN_RATING

_RATING_KEYS = [c.key for c in CATEGORIES]

_RATING_COLUMNS = ",\n    ".join(
    f"{key} INTEGER NOT NULL CHECK ({key} BETWEEN {MIN_RATING} AND {MAX_RATING})"
    for key in _RATING_KEYS
)

# Every statement is "IF NOT EXISTS": running this on an older database adds the
# tables it lacks and leaves the data alone. Columns added to an existing table
# are listed in ADDED_COLUMNS.
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id         INTEGER PRIMARY KEY,
    forum_channel_id INTEGER NOT NULL,
    manager_role_id  INTEGER,
    ping_role_id     INTEGER,
    updated_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS missions (
    thread_id          INTEGER PRIMARY KEY,
    channel_id         INTEGER NOT NULL,
    title              TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'closed')),
    created_at         TEXT NOT NULL,
    closed_at          TEXT,
    report_posted_at   TEXT,
    prompt_posted_at   TEXT,
    prompt_message_id  INTEGER,
    report_message_ids TEXT
);

CREATE TABLE IF NOT EXISTS submissions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    thread_id    INTEGER NOT NULL REFERENCES missions (thread_id),
    user_id      INTEGER NOT NULL,
    user_name    TEXT NOT NULL,
    {_RATING_COLUMNS},
    comment      TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL,
    message_id   INTEGER,
    published    INTEGER NOT NULL DEFAULT 0,
    UNIQUE (thread_id, user_id)
);
"""

# (table, column, definition) for columns that older databases do not have yet.
# message_id: the public post of a submission. published: that post is up to date.
ADDED_COLUMNS = (
    ("submissions", "message_id", "INTEGER"),
    ("submissions", "published", "INTEGER NOT NULL DEFAULT 0"),
    ("missions", "prompt_message_id", "INTEGER"),
    ("missions", "report_message_ids", "TEXT"),
)


class SaveResult(Enum):
    CREATED = "created"
    UPDATED = "updated"
    CLOSED = "closed"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self._conn.executescript(SCHEMA)
        self._add_missing_columns()

    def _add_missing_columns(self) -> None:
        for table, column, definition in ADDED_COLUMNS:
            existing = {row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")}
            if column not in existing:
                with self._conn:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def close(self) -> None:
        self._conn.close()

    # Server settings

    def get_settings(self, guild_id: int) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM guild_settings WHERE guild_id = ?", (guild_id,)
        ).fetchone()

    def save_settings(
        self,
        guild_id: int,
        forum_channel_id: int,
        manager_role_id: int | None = None,
        ping_role_id: int | None = None,
    ) -> None:
        """Replace the server's settings. An omitted role is cleared."""
        with self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO guild_settings "
                "(guild_id, forum_channel_id, manager_role_id, ping_role_id, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (guild_id, forum_channel_id, manager_role_id, ping_role_id, _now()),
            )

    def delete_settings(self, guild_id: int) -> bool:
        with self._conn:
            cursor = self._conn.execute(
                "DELETE FROM guild_settings WHERE guild_id = ?", (guild_id,)
            )
        return cursor.rowcount == 1

    def count_settings(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM guild_settings").fetchone()[0]

    # Missions

    def ensure_mission(self, thread_id: int, channel_id: int, title: str) -> sqlite3.Row:
        """Register the mission if it is new, refresh its title, and return it."""
        with self._conn:
            self._conn.execute(
                "INSERT INTO missions (thread_id, channel_id, title, created_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT (thread_id) DO UPDATE SET title = excluded.title",
                (thread_id, channel_id, title, _now()),
            )
        return self.get_mission(thread_id)

    def get_mission(self, thread_id: int) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM missions WHERE thread_id = ?", (thread_id,)
        ).fetchone()

    def list_recent_missions(self, channel_id: int, limit: int = 15) -> list[sqlite3.Row]:
        """Return the most recent missions in a forum that have at least one rating."""
        return self._conn.execute(
            "SELECT * FROM missions "
            "WHERE channel_id = ? "
            "AND EXISTS (SELECT 1 FROM submissions s WHERE s.thread_id = missions.thread_id) "
            "ORDER BY thread_id DESC LIMIT ?",
            (channel_id, limit),
        ).fetchall()

    def close_mission(self, thread_id: int) -> None:
        """Stop accepting submissions. Keeps the first closure timestamp."""
        with self._conn:
            self._conn.execute(
                "UPDATE missions SET status = 'closed', closed_at = ? "
                "WHERE thread_id = ? AND status = 'open'",
                (_now(), thread_id),
            )

    def reopen_mission(self, thread_id: int) -> bool:
        """Accept submissions again. Returns False if the mission was not closed."""
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE missions SET status = 'open', closed_at = NULL, "
                "report_posted_at = NULL WHERE thread_id = ? AND status = 'closed'",
                (thread_id,),
            )
        return cursor.rowcount == 1

    def mark_report_posted(self, thread_id: int, message_ids: Sequence[int] = ()) -> None:
        encoded = json.dumps(list(message_ids)) if message_ids else None
        with self._conn:
            self._conn.execute(
                "UPDATE missions SET report_posted_at = ?, report_message_ids = ? "
                "WHERE thread_id = ?",
                (_now(), encoded, thread_id),
            )

    def get_report_message_ids(self, thread_id: int) -> list[int]:
        mission = self.get_mission(thread_id)
        if mission is None or not mission["report_message_ids"]:
            return []
        return list(json.loads(mission["report_message_ids"]))

    def mark_prompt_posted(self, thread_id: int, message_id: int | None = None) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE missions SET prompt_posted_at = ?, prompt_message_id = ? "
                "WHERE thread_id = ?",
                (_now(), message_id, thread_id),
            )

    # Submissions

    def save_submission(
        self,
        thread_id: int,
        user_id: int,
        user_name: str,
        ratings: dict[str, int],
    ) -> SaveResult:
        """Insert or replace a user's ratings, only while the mission is open.

        The ``comment`` column is not touched: it only holds comments written in
        the form of an earlier version, and a new rating must not erase them.
        """
        mission = self.get_mission(thread_id)
        if mission is None or mission["status"] != "open":
            return SaveResult.CLOSED
        existed = self.get_submission(thread_id, user_id) is not None

        columns = ["thread_id", "user_id", "user_name", *_RATING_KEYS, "submitted_at"]
        values = [
            thread_id,
            user_id,
            user_name,
            *(ratings[key] for key in _RATING_KEYS),
            _now(),
        ]
        updates = ", ".join(f"{column} = excluded.{column}" for column in columns[2:])
        updates += ", published = 0"  # the public post, if any, is now out of date
        with self._conn:
            self._conn.execute(
                f"INSERT INTO submissions ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' * len(columns))}) "
                f"ON CONFLICT (thread_id, user_id) DO UPDATE SET {updates}",
                values,
            )
        return SaveResult.UPDATED if existed else SaveResult.CREATED

    def mark_published(self, thread_id: int, user_id: int, message_id: int) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE submissions SET message_id = ?, published = 1 "
                "WHERE thread_id = ? AND user_id = ?",
                (message_id, thread_id, user_id),
            )

    def get_submission(self, thread_id: int, user_id: int) -> sqlite3.Row | None:
        return self._conn.execute(
            "SELECT * FROM submissions WHERE thread_id = ? AND user_id = ?",
            (thread_id, user_id),
        ).fetchone()

    def list_submissions(self, thread_id: int) -> list[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM submissions WHERE thread_id = ? ORDER BY id", (thread_id,)
        ).fetchall()

    def count_submissions(self, thread_id: int) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM submissions WHERE thread_id = ?", (thread_id,)
        ).fetchone()[0]
