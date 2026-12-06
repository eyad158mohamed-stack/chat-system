"""
server/metrics/routes.py
Owner: Student 4 (UI, Monitoring & Evaluation)

Web addresses for monitoring. Student 1's server/app.py adds them with:
    app.include_router(metrics_routes.router)

    GET /metrics            -> one JSON snapshot (handy for the report)
    GET /metrics/stream     -> Server-Sent Events: one snapshot every second
    GET /dashboard          -> the live dashboard page (client/dashboard.html)
    GET /dashboard/qr.png   -> the QR code image that Student 1's run.py saves
"""
import asyncio
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

from server.metrics import collector

# Student 1's connection manager knows WHICH users are online.
# Until Student 1's code exists, this import fails and we skip that part.
try:
    from server.core import connection_manager
except ImportError:
    connection_manager = None

PROJECT_ROOT = Path(__file__).resolve().parents[2]   # .../chat-system
DASHBOARD_FILE = PROJECT_ROOT / "client" / "dashboard.html"
QR_FILE = PROJECT_ROOT / "docs" / "qr.png"

router = APIRouter()


def full_snapshot():
    """Collector numbers + the list of online users (if S1's code is there)."""
    snap = collector.snapshot()
    online = []
    if connection_manager is not None and hasattr(connection_manager, "online_users"):
        online = sorted(connection_manager.online_users())
    snap["online_users"] = online
    return snap


@router.get("/metrics")
def metrics_json():
    return full_snapshot()


@router.get("/metrics/stream")
async def metrics_stream(request: Request):
    async def events():
        while True:
            if await request.is_disconnected():   # dashboard tab was closed
                break
            # SSE format: "data: <one line of JSON>" followed by a blank line
            yield f"data: {json.dumps(full_snapshot())}\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/dashboard")
def dashboard_page():
    if not DASHBOARD_FILE.exists():
        raise HTTPException(404, "client/dashboard.html not found yet")
    return FileResponse(DASHBOARD_FILE)


@router.get("/dashboard/qr.png")
def dashboard_qr():
    if not QR_FILE.exists():
        raise HTTPException(404, "docs/qr.png not found (run.py creates it)")
    return FileResponse(QR_FILE)