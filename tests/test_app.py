from server import app
from server.core import connection_manager
from server.core.session import Session
from server.features import auth


def test_app_registers_auth_and_group_routes_and_online_provider():
    routes = app.app.openapi()["paths"]

    assert "post" in routes["/api/register"]
    assert "post" in routes["/api/login"]
    assert "get" in routes["/api/users"]
    assert "get" in routes["/api/groups"]
    assert "post" in routes["/api/groups"]

    session = Session("integration-user", "ws")
    connection_manager.register(session)
    try:
        assert "integration-user" in auth._online_users_provider()
    finally:
        connection_manager.unregister(session)
