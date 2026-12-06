from pathlib import Path
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from server.metrics.routes import router as metrics_router  # Student 4

app = FastAPI()
app.include_router(metrics_router)  # /metrics, /metrics/stream, /dashboard (before the mount below)

CLIENT_DIR = Path(__file__).resolve().parent.parent / "client"
app.mount("/", StaticFiles(directory=CLIENT_DIR, html=True), name="client")