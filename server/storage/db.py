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


async def create_user(username: str, pw_hash: bytes, salt: bytes) -> bool:
    """Insert a user; return False when the username is already registered."""
    async with _lock:
        connection = _require_connection()
        cursor = connection.execute(
            "INSERT OR IGNORE INTO users (username, pw_hash, salt, created_at) "
            "VALUES (?, ?, ?, ?)",
            (username, pw_hash, salt, int(time.time())),
        )
        connection.commit()
        return cursor.rowcount == 1


async def password_record(username: str) -> tuple[bytes, bytes] | None:
    """Return ``(password_hash, salt)`` for a user, or None if absent."""
    async with _lock:
        row = _require_connection().execute(
            "SELECT pw_hash, salt FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row is None:
        return None
    return bytes(row["pw_hash"]), bytes(row["salt"])


async def create_token(token: str, username: str) -> None:
    """Persist a login token for a registered user."""
    async with _lock:
        connection = _require_connection()
        connection.execute(
            "INSERT INTO tokens (token, username, created_at) VALUES (?, ?, ?)",
            (token, username, int(time.time())),
        )
        connection.commit()


async def user_for_token(token: str) -> str | None:
    """Look up the username associated with a bearer token."""
    async with _lock:
        row = _require_connection().execute(
            "SELECT username FROM tokens WHERE token = ?", (token,)
        ).fetchone()
    return str(row["username"]) if row is not None else None


async def users() -> list[str]:
    """Return registered usernames in stable alphabetical order."""
    async with _lock:
        rows = _require_connection().execute(
            "SELECT username FROM users ORDER BY username COLLATE NOCASE"
        ).fetchall()
    return [str(row["username"]) for row in rows]


async def create_group(name: str, created_by: str, members: list[str]) -> int:
    """Create a group and add its creator and requested users as members.

    Raises ValueError if any requested member does not exist. The database
    transaction prevents a partially created group if validation fails.
    """
    usernames = list(dict.fromkeys([created_by, *members]))
    async with _lock:
        connection = _require_connection()
        try:
            connection.execute("BEGIN")
            existing = {
                str(row["username"])
                for row in connection.execute(
                    f"SELECT username FROM users WHERE username IN ({','.join('?' for _ in usernames)})",
                    usernames,
                ).fetchall()
            }
            missing = sorted(set(usernames) - existing)
            if missing:
                raise ValueError(f"Unknown group member(s): {', '.join(missing)}")
            cursor = connection.execute(
                "INSERT INTO groups_ (name, created_by, created_at) VALUES (?, ?, ?)",
                (name, created_by, int(time.time())),
            )
            group_id = int(cursor.lastrowid)
            connection.executemany(
                "INSERT INTO group_members (group_id, username) VALUES (?, ?)",
                [(group_id, username) for username in usernames],
            )
            connection.commit()
            return group_id
        except Exception:
            connection.rollback()
            raise


async def groups_for_user(username: str) -> list[dict[str, object]]:
    """Return groups the user belongs to, including each group's members."""
    async with _lock:
        connection = _require_connection()
        group_rows = connection.execute(
            """SELECT g.id, g.name FROM groups_ AS g
               JOIN group_members AS mine ON mine.group_id = g.id
               WHERE mine.username = ? ORDER BY g.id""",
            (username,),
        ).fetchall()
        result: list[dict[str, object]] = []
        for group in group_rows:
            member_rows = connection.execute(
                "SELECT username FROM group_members WHERE group_id = ? ORDER BY username COLLATE NOCASE",
                (int(group["id"]),),
            ).fetchall()
            result.append(
                {
                    "id": int(group["id"]),
                    "name": str(group["name"]),
                    "members": [str(row["username"]) for row in member_rows],
                }
            )
    return result


async def group_members(group_id: int) -> list[str] | None:
    """Return a group's member names, or None when the group is absent."""
    async with _lock:
        connection = _require_connection()
        exists = connection.execute(
            "SELECT 1 FROM groups_ WHERE id = ?", (group_id,)
        ).fetchone()
        if exists is None:
            return None
        rows = connection.execute(
            "SELECT username FROM group_members WHERE group_id = ? ORDER BY username COLLATE NOCASE",
            (group_id,),
        ).fetchall()
    return [str(row["username"]) for row in rows]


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
