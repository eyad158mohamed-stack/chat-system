import asyncio

from server.core import connection_manager, router
from server.core.session import Session
from server.storage import db


def test_duplicate_is_stored_once(tmp_path):
    async def run():
        await db.init_db(tmp_path / "t.db")
        session = Session("bob", "ws")
        connection_manager.register(session)
        env = {"type": "msg", "id": "m1", "to": "bob", "body": "hi"}
        first = await router.handle_message("alice", env)
        second = await router.handle_message("alice", env)
        assert first["seq"] == second["seq"]
        assert session.queue.qsize() == 1
        connection_manager.unregister(session)
        await db.close_db()

    asyncio.run(run())