import time

from server.core import connection_manager
from server.metrics import collector as metrics
from server.storage import db

try:
    from server.features import groups
except ImportError:
    groups = None


def now_ms():
    return int(time.time() * 1000)


async def get_recipients(sender, to):
    if groups is not None:
        return await groups.recipients(sender, to)
    if to.startswith("group:"):
        return [sender]
    return [to]


async def handle_message(user, env):
    started = time.perf_counter()
    if groups is None:
        recipients = await get_recipients(user, env["to"])
    else:
        try:
            recipients = await groups.recipients(user, env["to"])
        except groups.Forbidden as error:
            return {
                "type": "error",
                "code": "forbidden",
                "detail": str(error),
            }

    seq, is_new = await db.save_message(env["id"], user, env["to"], env["body"])
    if is_new:
        out = {
            "type": "msg",
            "id": env["id"],
            "seq": seq,
            "from": user,
            "to": env["to"],
            "body": env["body"],
            "ts": now_ms(),
        }
        for name in set(recipients) | {user}:
            for session in connection_manager.sessions_for(name):
                session.push(out)
    metrics.processing_time((time.perf_counter() - started) * 1000)  # receive -> fan-out done
    return {"type": "ack", "id": env["id"], "seq": seq}


async def backlog(user, after_seq):
    rows = await db.messages_for_user(user, after_seq)
    return [{"type": "msg", **row} for row in rows]
