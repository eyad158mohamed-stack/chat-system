"""Tests for Student 3's SQLite persistence layer (standard library only)."""

import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path

from server.storage import db


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "chat.db"
        asyncio.run(db.init_db(self.database_path))

    def tearDown(self):
        asyncio.run(db.close_db())
        self.temp_dir.cleanup()

    def test_saving_same_message_id_twice_keeps_one_row(self):
        first_seq, first_is_new = asyncio.run(
            db.save_message("message-001", "alice", "bob", "hello")
        )
        retry_seq, retry_is_new = asyncio.run(
            db.save_message("message-001", "alice", "bob", "hello")
        )

        self.assertEqual((first_seq, first_is_new), (1, True))
        self.assertEqual((retry_seq, retry_is_new), (first_seq, False))
        self.assertEqual(len(asyncio.run(db.messages_for_user("bob", 0))), 1)

    def test_users_tokens_and_group_membership(self):
        self.assertTrue(asyncio.run(db.create_user("alice", b"hash-a", b"salt-a")))
        self.assertTrue(asyncio.run(db.create_user("bob", b"hash-b", b"salt-b")))
        self.assertFalse(asyncio.run(db.create_user("alice", b"other", b"salt")))
        self.assertEqual(
            asyncio.run(db.password_record("alice")), (b"hash-a", b"salt-a")
        )

        asyncio.run(db.create_token("token-a", "alice"))
        self.assertEqual(asyncio.run(db.user_for_token("token-a")), "alice")
        self.assertIsNone(asyncio.run(db.user_for_token("missing")))
        self.assertEqual(asyncio.run(db.users()), ["alice", "bob"])

        group_id = asyncio.run(db.create_group("Study group", "alice", ["bob"]))
        self.assertEqual(asyncio.run(db.group_members(group_id)), ["alice", "bob"])
        self.assertEqual(
            asyncio.run(db.groups_for_user("bob")),
            [{"id": group_id, "name": "Study group", "members": ["alice", "bob"]}],
        )
        with self.assertRaisesRegex(ValueError, "Unknown group member"):
            asyncio.run(db.create_group("Invalid group", "alice", ["nobody"]))

    def test_history_is_ordered_filtered_and_resumes_after_sequence(self):
        incoming_seq, _ = asyncio.run(
            db.save_message("incoming-01", "alice", "bob", "for bob")
        )
        outgoing_seq, _ = asyncio.run(
            db.save_message("outgoing-01", "bob", "carol", "from bob")
        )
        asyncio.run(db.save_message("private-001", "alice", "carol", "for carol"))

        # Create group 1 with Bob as a member. Group messages are stored once.
        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute(
                "INSERT INTO groups_ (name, created_by, created_at) VALUES (?, ?, ?)",
                ("Study group", "alice", 1),
            )
            connection.execute(
                "INSERT INTO group_members (group_id, username) VALUES (?, ?)",
                (1, "bob"),
            )
            connection.commit()
        finally:
            connection.close()

        asyncio.run(db.save_message("group-msg-01", "alice", "group:1", "for the group"))

        bob_history = asyncio.run(db.messages_for_user("bob", 0))
        self.assertEqual(
            [message["id"] for message in bob_history],
            ["incoming-01", "outgoing-01", "group-msg-01"],
        )
        self.assertEqual(
            [message["seq"] for message in bob_history],
            sorted(message["seq"] for message in bob_history),
        )
        self.assertEqual(
            [message["id"] for message in asyncio.run(
                db.messages_for_user("bob", incoming_seq)
            )],
            ["outgoing-01", "group-msg-01"],
        )
        self.assertEqual(
            [message["id"] for message in asyncio.run(db.messages_for_user("carol", 0))],
            ["outgoing-01", "private-001"],
        )
        self.assertEqual(outgoing_seq, 2)


if __name__ == "__main__":
    unittest.main()
