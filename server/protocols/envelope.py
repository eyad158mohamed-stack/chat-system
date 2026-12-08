"""envelope.py - Owner: Student 2.
The ONE message format used by both protocols (see PROTOCOLS.md).
Only this file builds or parses JSON messages. Nobody concatenates strings by hand.
"""
import json
import re

MAX_RAW_BYTES = 16 * 1024     # biggest frame / request we accept
MAX_BODY_CHARS = 4000         # biggest chat text
# Same rules as Student 3's auth.py (usernames) and groups.py (group ids).
_USER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")
_GROUP_RE = re.compile(r"^group:[1-9][0-9]{0,8}$")


class EnvelopeError(Exception):
    """Raised for any bad incoming message. The connection stays open."""
    code = "bad_request"

    def __init__(self, detail, msg_id=None):
        super().__init__(detail)
        self.detail = detail
        self.msg_id = msg_id      # the offending message id, if we could read it


def decode(raw):
    """Turn raw text/bytes from the network into a validated dict.
    Returns {"type":"msg","id","to","body"}, {"type":"sync","after"} or {"type":"pong"}."""
    size = len(raw) if isinstance(raw, (bytes, bytearray)) else len(raw.encode("utf-8"))
    if size > MAX_RAW_BYTES:
        raise EnvelopeError("message too large")
    try:
        obj = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise EnvelopeError("not valid JSON")
    if not isinstance(obj, dict):
        raise EnvelopeError("top level must be a JSON object")

    mid = obj.get("id") if isinstance(obj.get("id"), str) else None
    kind = obj.get("type")

    if kind == "msg":
        if not isinstance(mid, str) or not (8 <= len(mid) <= 64):
            raise EnvelopeError("id must be a string of 8-64 characters", mid)
        to = obj.get("to")
        if not isinstance(to, str) or not (_USER_RE.match(to) or _GROUP_RE.match(to)):
            raise EnvelopeError("to must be a username or group:<number>", mid)
        body = obj.get("body")
        if not isinstance(body, str) or body.strip() == "":
            raise EnvelopeError("body must be a non-empty string", mid)
        if len(body) > MAX_BODY_CHARS:
            raise EnvelopeError("body longer than %d characters" % MAX_BODY_CHARS, mid)
        # NOTE: body is returned EXACTLY as received (no strip, no change).
        return {"type": "msg", "id": mid, "to": to, "body": body}

    if kind == "sync":
        after = obj.get("after", 0)
        if isinstance(after, bool) or not isinstance(after, int) or after < 0:
            raise EnvelopeError("after must be an integer >= 0")
        return {"type": "sync", "after": after}

    if kind == "pong":
        # Reply to the server's {"type":"ping"}. It only proves "this phone is alive".
        return {"type": "pong"}

    raise EnvelopeError("unknown type (allowed: msg, sync, pong)", mid)


def encode(obj):
    """dict -> ONE-LINE JSON text. ensure_ascii=False keeps Arabic readable.
    JSON escapes quotes, backslashes, newlines and tabs, so the result never
    contains a raw newline (important for SSE)."""
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def make_msg(id, seq, sender, to, body, ts):
    return {"type": "msg", "id": id, "seq": seq, "from": sender, "to": to,
            "body": body, "ts": ts}


def make_ack(id, seq):
    return {"type": "ack", "id": id, "seq": seq}


def make_error(code, detail, id=None):
    e = {"type": "error", "code": code, "detail": detail}
    if id:
        e["id"] = id              # lets the client stop retrying that message
    return e


def make_ping():
    return {"type": "ping"}
