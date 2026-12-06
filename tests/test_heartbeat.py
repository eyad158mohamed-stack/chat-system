import asyncio
import time

from server.core import connection_manager, heartbeat
from server.core.session import Session


def test_heartbeat_pings_active_sessions_and_closes_idle_sessions():
    async def run():
        active = Session("active-user", "ws")
        idle = Session("idle-user", "sse")
        idle.last_seen = time.monotonic() - 10
        connection_manager.register(active)
        connection_manager.register(idle)

        try:
            await heartbeat.heartbeat_tick(send_ping=False)
            assert active.queue.empty()
            assert idle.closed
            assert active in connection_manager.sessions_for("active-user")
            assert idle not in connection_manager.sessions_for("idle-user")

            await heartbeat.heartbeat_tick(send_ping=True)
            assert await active.queue.get() == {"type": "ping"}
        finally:
            await active.close()
            await idle.close()

    asyncio.run(run())
