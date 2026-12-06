from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from server.storage import db


@asynccontextmanager
async def lifespan(app):
    await db.init_db()
    yield
    await db.close_db()


app = FastAPI(lifespan=lifespan)

CLIENT_DIR = Path(__file__).resolve().parent.parent / "client"
app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")