import asyncio
import time

from server import config


class Session:
    def __init__(self, user, protocol):
        self.user = user
        self.protocol = protocol
        self.queue = asyncio.Queue(maxsize=config.SEND_QUEUE_MAX)
        self.last_seen = time.monotonic()
        self.closed = False

    def push(self, event: dict):
        if self.closed:
            return
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            asyncio.create_task(self.close())

    def touch(self):
        self.last_seen = time.monotonic()

    async def writer_loop(self):
        raise NotImplementedError

    async def close(self):
        if self.closed:
            return
        self.closed = True
        from server.core import connection_manager
        connection_manager.unregister(self)