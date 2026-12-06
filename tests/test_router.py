import asyncio
from types import SimpleNamespace

from server.core import connection_manager, router
from server.core.session import Session
from server.storage import db


def test_duplicate_is_stored_once(tmp_path):
    async def run():
        await db.init_db(tmp_path / "duplicate.db")
        session = Session("bob", "ws")
        connection_manager.register(session)
        env = {"type": "msg", "id": "m1", "to": "bob", "body": "hi"}

        try:
            first = await router.handle_message("alice", env)
            second = await router.handle_message("alice", env)
            assert first["seq"] == second["seq"]
            assert session.queue.qsize() == 1
        finally:
            await session.close()
            await db.close_db()

    asyncio.run(run())


def test_ack_is_returned_after_message_is_stored(tmp_path, monkeypatch):
    async def run():
        await db.init_db(tmp_path / "ack.db")
        env = {"type": "msg", "id": "ack-1", "to": "bob", "body": "saved"}

        try:
            ack = await router.handle_message("alice", env)
            rows = await db.messages_for_user("bob", 0)
            assert ack["type"] == "ack"
            assert len(rows) == 1
            assert rows[0]["id"] == ack["id"]
            assert rows[0]["seq"] == ack["seq"]
        finally:
            await db.close_db()

    asyncio.run(run())


def test_full_session_queue_does_not_block_other_sessions(tmp_path):
    async def run():
        await db.init_db(tmp_path / "queues.db")
        full = Session("bob", "ws")
        full.queue = asyncio.Queue(maxsize=1)
        full.queue.put_nowait({"type": "occupied"})
        available = Session("bob", "sse")
        connection_manager.register(full)
        connection_manager.register(available)
        env = {"type": "msg", "id": "queue-1", "to": "bob", "body": "hello"}

        try:
            ack = await router.handle_message("alice", env)
            await asyncio.sleep(0)
            assert ack["type"] == "ack"
            assert full.closed
            message = await available.queue.get()
            assert message["type"] == "msg"
            assert message["id"] == "queue-1"
            assert message["seq"] == ack["seq"]
            assert message["from"] == "alice"
            assert message["to"] == "bob"
            assert message["body"] == "hello"
        finally:
            await full.close()
            await available.close()
            await db.close_db()

    asyncio.run(run())


def test_message_to_bob_does_not_reach_carol(tmp_path):
    async def run():
        await db.init_db(tmp_path / "private.db")
        bob = Session("bob", "ws")
        carol = Session("carol", "ws")
        connection_manager.register(bob)
        connection_manager.register(carol)
        env = {"type": "msg", "id": "private-1", "to": "bob", "body": "for bob"}

        try:
            await router.handle_message("alice", env)
            assert bob.queue.qsize() == 1
            assert carol.queue.empty()
        finally:
            await bob.close()
            await carol.close()
            await db.close_db()

    asyncio.run(run())


def test_backlog_returns_only_messages_after_sequence_in_order(tmp_path):
    async def run():
        await db.init_db(tmp_path / "backlog.db")
        first_seq, _ = await db.save_message("backlog-1", "alice", "bob", "one")
        await db.save_message("backlog-2", "alice", "bob", "two")
        await db.save_message("backlog-3", "alice", "bob", "three")

        try:
            messages = await router.backlog("bob", first_seq)
            assert [message["id"] for message in messages] == [
                "backlog-2",
                "backlog-3",
            ]
            assert [message["type"] for message in messages] == ["msg", "msg"]
            assert [message["seq"] for message in messages] == sorted(
                message["seq"] for message in messages
            )
        finally:
            await db.close_db()

    asyncio.run(run())


def test_forbidden_group_send_returns_error_without_saving(tmp_path, monkeypatch):
    class Forbidden(Exception):
        pass

    async def recipients(sender, recipient):
        raise Forbidden("not a group member")

    async def run():
        await db.init_db(tmp_path / "forbidden.db")
        monkeypatch.setattr(
            router,
            "groups",
            SimpleNamespace(Forbidden=Forbidden, recipients=recipients),
        )
        env = {"type": "msg", "id": "forbidden-1", "to": "group:7", "body": "hello"}

        try:
            result = await router.handle_message("alice", env)
            assert result == {
                "type": "error",
                "code": "forbidden",
                "detail": "not a group member",
            }
            assert await db.messages_for_user("alice", 0) == []
        finally:
            monkeypatch.setattr(router, "groups", None)
            await db.close_db()

    asyncio.run(run())
