"""Shared test helpers for Student 2's protocol tests.
Every test gets a FRESH empty SQLite file, so tests never see each other's messages."""
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

# Lets plain `pytest` (not only `python -m pytest`) import the `server` package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def client(tmp_path, monkeypatch):
    from server.storage import db
    # db.init_db() is called with no argument all over the code base, so we change
    # its DEFAULT path to a temporary file for the duration of one test.
    monkeypatch.setattr(db.init_db, "__defaults__", (tmp_path / "test.db",))
    from server.app import app
    with TestClient(app) as c:          # "with" runs the app's startup (DB + heartbeat)
        yield c

