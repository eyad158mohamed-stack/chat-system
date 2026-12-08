import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from server.core import connection_manager, heartbeat
from server.features import auth, groups
from server.metrics.routes import router as metrics_router  # Student 4
from server.protocols import http_sse_protocol, ws_protocol
from server.storage import db


@asynccontextmanager
async def lifespan(app):
    await db.init_db()
    heartbeat_task = asyncio.create_task(heartbeat.heartbeat_loop())
    try:
        yield
    finally:
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
        await db.close_db()


app = FastAPI(lifespan=lifespan)

# Student 3: /api/register, /api/login, /api/users, /api/groups (online dots from S1's connection manager)
auth.set_online_users_provider(connection_manager.online_users)
app.include_router(auth.router)
app.include_router(groups.router)
# Student 2: Protocol A (/ws) and Protocol B (/api/messages, /api/stream)
app.include_router(ws_protocol.router)
app.include_router(http_sse_protocol.router)
# Student 4: /metrics, /metrics/stream, /dashboard
app.include_router(metrics_router)

CLIENT_DIR = Path(__file__).resolve().parent.parent / "client"
app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")  # keep last
