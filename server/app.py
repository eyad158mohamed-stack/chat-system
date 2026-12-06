import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from server.core import heartbeat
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

CLIENT_DIR = Path(__file__).resolve().parent.parent / "client"
app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")