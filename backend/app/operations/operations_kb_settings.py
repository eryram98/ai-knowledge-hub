"""Stored KB enable/disable flag (F12).

A KB without a row is enabled, so an existing dev DB and a newly configured KB
need nothing. The table sits in the same database file as the status
repository and is created if missing (no reseed).

A disabled KB keeps its documents and indexes and still takes uploads; the
router and /search skip it until it is enabled again.
"""

import os
import sqlite3
from datetime import datetime, timezone


class SQLiteKbSettings(object):
    """Each operation owns its connection, so the API's worker threads can use it."""

    def __init__(self, database_path):
        if not database_path or database_path == ":memory:":
            raise ValueError("database_path must be a persistent file path")
        self.database_path = os.path.abspath(database_path)
        os.makedirs(os.path.dirname(self.database_path), exist_ok=True)
        connection = self._connect()
        try:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS kb_settings (
                    kb_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                );
            """)
        finally:
            connection.close()

    def _connect(self):
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def enabled_map(self, kb_ids):
        """{kb_id: bool} for the given KBs, in their order; a KB without a row is enabled."""
        connection = self._connect()
        try:
            rows = connection.execute("SELECT kb_id, enabled FROM kb_settings").fetchall()
        finally:
            connection.close()
        stored = {row["kb_id"]: bool(row["enabled"]) for row in rows}
        return {kb_id: stored.get(kb_id, True) for kb_id in kb_ids}

    def enabled_kb_ids(self, kb_ids):
        """The enabled KBs among kb_ids, in their order."""
        return [kb_id for kb_id, enabled in self.enabled_map(kb_ids).items() if enabled]

    def set_enabled(self, kb_id, enabled):
        """Store the flag (insert or update)."""
        timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        connection = self._connect()
        try:
            with connection:
                connection.execute(
                    "INSERT INTO kb_settings (kb_id, enabled, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(kb_id) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at",
                    (kb_id, 1 if enabled else 0, timestamp),
                )
        finally:
            connection.close()
