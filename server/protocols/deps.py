"""deps.py - Owner: Student 2.
The ONE place where my protocol code touches the other students' modules.
If a teammate renames something, only this file changes.

  Student 1: server/core (Session, connection_manager, router)
  Student 3: server/features (auth, groups)
  Student 4: server/metrics (collector) - optional until S4 merges
"""
import inspect

from server.core import connection_manager as conn
from server.core import router as core
from server.core.session import Session
from server.features import auth
from server.features.groups import Forbidden

try:
    from server.metrics import collector as metrics
except ImportError:                       # Student 4's metrics not merged yet

    class _NoMetrics:
        """Accepts any metrics call and does nothing."""

        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    metrics = _NoMetrics()


async def user_from_token(token):
    """Token -> username, or None.
    Student 3's auth.user_from_token is async (it reads SQLite), so we await it.
    Written to work whether it is async or not."""
    if not token:
        return None
    user = auth.user_from_token(token)
    if inspect.isawaitable(user):
        user = await user
    return user


def touch(session):
    """Mark a session as alive, so Student 1's heartbeat does not close it."""
    if hasattr(session, "touch"):
        session.touch()
    else:
        import time
        session.last_seen = time.monotonic()
