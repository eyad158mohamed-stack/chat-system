import asyncio
import time

from server import config
from server.core import connection_manager


async def heartbeat_tick(send_ping: bool) -> None:
    now = time.monotonic()

    for user in connection_manager.online_users():
        for session in connection_manager.sessions_for(user):
            if session.closed:
                continue
            if now - session.last_seen > config.DEAD_AFTER:
                await session.close()
            elif send_ping:
                session.push({"type": "ping"})


async def heartbeat_loop() -> None:
    next_ping = time.monotonic() + config.PING_INTERVAL

    while True:
        now = time.monotonic()
        send_ping = now >= next_ping
        await heartbeat_tick(send_ping)
        if send_ping:
            next_ping = now + config.PING_INTERVAL
        await asyncio.sleep(2)
