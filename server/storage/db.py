"""SQLite access layer for Student 3's storage module.

The core router awaits ``save_message`` before acknowledging a message. This
module therefore exposes async functions, while keeping each short SQLite
operation protected by one lock and committing before returning.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "chat.db"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")

_connection: sqlite3.Connection | None = None
_database_path: Path | None = None
_lock = asyncio.Lock()


def _require_connection() -> sqlite3.Connection:
    if _connection is None:
        raise RuntimeError("Database is not initialized; call await init_db() first")
    return _connection


async def init_db(db_path: str | Path = DEFAULT_DB_PATH) -> None:
    """Open the database, create its parent directory, and apply schema.sql."""
    global _connection, _database_path

    path = Path(db_path).expanduser().resolve()
    async with _lock:
        if _connection is not None:
            if _database_path == path:
                return
            _connection.close()
            _connection = None

        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, check_same_thread=False)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8-sig"))
        connection.commit()
        _connection = connection
        _database_path = path


async def close_db() -> None:
    """Close the database connection; safe to call more than once."""
    global _connection, _database_path

    async with _lock:
        if _connection is not None:
            _connection.close()
            _connection = None
            _database_path = None


async def save_message(
    msg_id: str,
    sender: str,
    recipient: str,
    body: str,
) -> tuple[int, bool]:
    """Persist a message and return ``(global_seq, is_new)`` after commit.

    Repeating a client-generated ``msg_id`` returns its original sequence and
    does not insert another row. The caller can safely acknowledge only after
    this coroutine returns.
    """
    async with _lock:
        connection = _require_connection()
        cursor = connection.execute(
            """INSERT OR IGNORE INTO messages
               (msg_id, sender, recipient, body, ts)
               VALUES (?, ?, ?, ?, ?)""",
            (msg_id, sender, recipient, body, int(time.time() * 1000)),
        )
        is_new = cursor.rowcount == 1
        if is_new:
            seq = int(cursor.lastrowid)
        else:
            row = connection.execute(
                "SELECT seq FROM messages WHERE msg_id = ?", (msg_id,)
            ).fetchone()
            if row is None:
                raise sqlite3.IntegrityError("Duplicate message id was not found")
            seq = int(row["seq"])

        connection.commit()
        return seq, is_new


async def messages_for_user(
    user: str,
    after_seq: int,
    limit: int = 500,
) -> list[dict[str, object]]:
    """Return the user's visible direct and group messages in sequence order."""
    if limit <= 0:
        raise ValueError("limit must be a positive integer")

    query = """SELECT seq, msg_id, sender, recipient, body, ts
               FROM messages
               WHERE seq > ?
                 AND (
                     recipient = ?
                     OR sender = ?
                     OR recipient IN (
                         SELECT 'group:' || group_id
                         FROM group_members
                         WHERE username = ?
                     )
                 )
               ORDER BY seq
               LIMIT ?"""

    async with _lock:
        connection = _require_connection()
        rows = connection.execute(
            query, (after_seq, user, user, user, limit)
        ).fetchall()

    return [
        {
            "seq": int(row["seq"]),
            "id": str(row["msg_id"]),
            "from": str(row["sender"]),
            "to": str(row["recipient"]),
            "body": str(row["body"]),
            "ts": int(row["ts"]),
        }
        for row in rows
    ]
