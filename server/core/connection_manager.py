from collections import defaultdict

from server.metrics import collector as metrics

_sessions = defaultdict(set)


def register(session):
    sessions = _sessions[session.user]
    if session not in sessions:
        sessions.add(session)
        metrics.connection_opened(session.protocol)


def unregister(session):
    """Safe to call twice."""
    users_set = _sessions.get(session.user)
    if users_set and session in users_set:
        users_set.discard(session)
        if not users_set:
            del _sessions[session.user]
        metrics.connection_closed(session.protocol)


def sessions_for(user):
    return list(_sessions.get(user, ()))


def online_users():
    return list(_sessions.keys())


def count():
    return sum(len(s) for s in _sessions.values())


def count_by_protocol():
    result = {}
    for sessions in _sessions.values():
        for s in sessions:
            result[s.protocol] = result.get(s.protocol, 0) + 1
    return result
