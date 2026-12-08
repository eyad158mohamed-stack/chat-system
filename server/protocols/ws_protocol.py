"""ws_protocol.py - Owner: Student 2.   PROTOCOL A: WebSocket + JSON  (endpoint /ws)

One TCP connection, full duplex. Each WebSocket text frame = exactly one JSON envelope.
Client -> server : msg, sync, pong
Server -> client : msg, ack, ping, error
"""
import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from server.protocols import envelope
from server.protocols.envelope import EnvelopeError
from server.protocols.deps import Session, conn, core, Forbidden, metrics, touch, user_from_token

router = APIRouter()


class WSSession(Session):
    """One open WebSocket. Everything we send goes through self.queue, and ONE
    task (writer_loop) writes to the socket, so frames never interleave."""

    def __init__(self, user, ws):
        super().__init__(user, "ws")
        self.ws = ws

    async def writer_loop(self):
        try:
            while True:
                event = await self.queue.get()
                if event is None:                    # sentinel: session closed
                    return
                text = envelope.encode(event)
                await self.ws.send_text(text)
                metrics.message_out(len(text.encode("utf-8")))
        except Exception:
            await self.close()                       # dead socket -> clean up

    async def close(self):
        if self.closed:
            return
        await super().close()                        # S1: unregister (+ metrics)
        try:
            self.queue.put_nowait(None)              # wake the writer so it ends
        except asyncio.QueueFull:
            pass
        try:
            await self.ws.close()                    # ends receive_text() in the endpoint
        except Exception:
            pass


async def handle_frame(session, raw):
    """Handle ONE incoming frame. Never raises: every problem becomes an error envelope."""
    env = {}
    try:
        env = envelope.decode(raw)
        if env["type"] == "msg":
            result = await core.handle_message(session.user, env)
            if result.get("type") == "error":        # S1's router reports "not a group member" this way
                result = dict(result, id=env["id"])  # add the id so the phone stops retrying
            session.push(result)                     # normally the ack
        elif env["type"] == "sync":
            for m in await core.backlog(session.user, env["after"]):
                session.push(m)
        # "pong": nothing to do, the frame itself already marked the phone alive
    except EnvelopeError as e:
        session.push(envelope.make_error("bad_request", e.detail, e.msg_id))
    except Forbidden as e:
        session.push(envelope.make_error("forbidden", str(getattr(e, "detail", e)), env.get("id")))
    except Exception:
        # A bug in another module (router, DB, groups) must not kill this phone's
        # connection. No id is sent, so the client keeps the message and retries.
        session.push(envelope.make_error("server_error", "internal error"))


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str = ""):
    user = await user_from_token(token)
    if not user:
        await ws.close(code=4401)                    # refused during the handshake
        return
    await ws.accept()
    session = WSSession(user, ws)
    conn.register(session)
    writer = asyncio.create_task(session.writer_loop())
    try:
        while True:
            raw = await ws.receive_text()
            touch(session)                           # any frame = the phone is alive
            metrics.message_in(len(raw.encode("utf-8")))
            await handle_frame(session, raw)
    except WebSocketDisconnect:
        pass                                         # normal: phone left
    except Exception:
        pass                                         # never let one phone crash the server
    finally:
        writer.cancel()
        await session.close()
