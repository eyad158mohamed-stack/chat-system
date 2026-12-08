"""http_sse_protocol.py - Owner: Student 2.   PROTOCOL B: HTTP REST + Server-Sent Events

  POST /api/messages           send one msg envelope, response body = ack
  GET  /api/stream             long-lived text/event-stream, server -> client only
  POST /api/heartbeat?sid=..   client says "I am alive" every 3 s
"""
import asyncio
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

from server.protocols import envelope
from server.protocols.envelope import EnvelopeError
from server.protocols.deps import Session, conn, core, Forbidden, metrics, touch, user_from_token

router = APIRouter()
KEEPALIVE_SECONDS = 15


class SSESession(Session):
    """One open event stream. The stream generator below plays the role of writer_loop."""

    def __init__(self, user):
        super().__init__(user, "sse")
        self.sid = uuid.uuid4().hex                   # lets /api/heartbeat find THIS stream

    async def writer_loop(self):
        pass                                          # the generator does the writing

    async def close(self):
        if self.closed:
            return
        await super().close()
        try:
            self.queue.put_nowait(None)               # sentinel wakes the generator
        except asyncio.QueueFull:
            try:
                self.queue.get_nowait()
                self.queue.put_nowait(None)
            except Exception:
                pass


def _bearer(request: Request):
    h = request.headers.get("authorization", "")
    return h[7:].strip() if h.lower().startswith("bearer ") else ""


def _json(obj, status=200):
    # we encode ourselves so Arabic stays readable and the format is identical to WS
    return Response(envelope.encode(obj), status_code=status,
                    media_type="application/json")


def _sse_frame(event):
    """One SSE event. encode() is one line, so ONE data: line is always safe."""
    kind = event.get("type", "message")
    out = ""
    if kind == "msg" and "seq" in event:
        out += "id: %s\n" % event["seq"]              # browser remembers it as Last-Event-ID
    out += "event: %s\ndata: %s\n\n" % (kind, envelope.encode(event))
    return out


@router.post("/api/messages")
async def post_message(request: Request):
    user = await user_from_token(_bearer(request))
    if not user:
        return _json(envelope.make_error("unauthorized", "login required"), 401)
    raw = await request.body()
    metrics.message_in(len(raw))
    env = {}                                          # so the except blocks can read env.get("id")
    try:
        env = envelope.decode(raw)
        if env["type"] != "msg":
            raise EnvelopeError("only type msg may be POSTed")
        result = await core.handle_message(user, env)
        if result.get("type") == "error":             # S1's router: "not a group member"
            status = 403 if result.get("code") == "forbidden" else 400
            return _json(dict(result, id=env["id"]), status)
        return _json(result, 200)                     # the ack
    except EnvelopeError as e:
        return _json(envelope.make_error("bad_request", e.detail, e.msg_id), 400)
    except Forbidden as e:
        return _json(envelope.make_error("forbidden", str(getattr(e, "detail", e)),
                                         env.get("id")), 403)
    except Exception:
        # Bug elsewhere: 500 without the id, so the client keeps the message and retries.
        return _json(envelope.make_error("server_error", "internal error"), 500)


@router.post("/api/heartbeat")
async def heartbeat(request: Request, sid: str = ""):
    user = await user_from_token(_bearer(request))
    if not user:
        return _json(envelope.make_error("unauthorized", "login required"), 401)
    for s in conn.sessions_for(user):
        if s.protocol == "sse" and getattr(s, "sid", None) == sid:
            touch(s)
    return Response(status_code=204)


@router.get("/api/stream")
async def stream(request: Request, token: str = "", after: int = 0):
    user = await user_from_token(token)
    if not user:
        return _json(envelope.make_error("unauthorized", "login required"), 401)
    last_id = request.headers.get("last-event-id", "")      # browser auto-resume wins
    if last_id.isdigit():
        after = int(last_id)

    session = SSESession(user)
    conn.register(session)

    async def gen():
        try:
            yield "retry: 1000\n\n"                          # reconnect hint (ms)
            yield _sse_frame({"type": "hello", "sid": session.sid})
            for m in await core.backlog(user, max(after, 0)):    # missed messages first
                yield _sse_frame(m)
            while True:
                try:
                    event = await asyncio.wait_for(session.queue.get(), KEEPALIVE_SECONDS)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"                  # comment line, client ignores it
                    continue
                if event is None:                            # session was closed
                    return
                frame = _sse_frame(event)
                yield frame
                metrics.message_out(len(frame.encode("utf-8")))
        finally:
            await session.close()

    return StreamingResponse(gen(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})
