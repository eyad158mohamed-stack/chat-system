import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from server.core import connection_manager, heartbeat
from server.features import auth, groups
from server.metrics.routes import router as metrics_router  # Student 4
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

# Student 3: /api/register, /api/login, /api/users (online dots come from S1's connection manager)
auth.set_online_users_provider(connection_manager.online_users)
app.include_router(auth.router)
app.include_router(groups.router)
# Student 4: /metrics, /metrics/stream, /dashboard
app.include_router(metrics_router)
# Student 2's protocol routers (/ws, /api/messages, /api/stream) go here when merged

CLIENT_DIR = Path(__file__).resolve().parent.parent / "client"
app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")  # keep last
