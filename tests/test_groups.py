"""API tests for group membership validation and creation."""


def _register_and_login(client, username: str) -> str:
    response = client.post(
        "/api/register",
        json={"user": username, "pass": "test-password"},
    )
    assert response.status_code == 201, response.text

    response = client.post(
        "/api/login",
        json={"user": username, "pass": "test-password"},
    )
    assert response.status_code == 200, response.text
    return response.json()["token"]


def test_create_group_rejects_fewer_than_three_members(client):
    token = _register_and_login(client, "creator")

    response = client.post(
        "/api/groups",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "Too small", "members": ["another"]},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "A group must have at least 3 members, including its creator."
    )


def test_create_group_accepts_three_unique_members_including_creator(client):
    token = _register_and_login(client, "creator")
    _register_and_login(client, "member-two")
    _register_and_login(client, "member-three")

    response = client.post(
        "/api/groups",
        headers={"Authorization": f"Bearer {token}"},
        json={"name": "Study group", "members": ["member-two", "member-three"]},
    )

    assert response.status_code == 201, response.text
    assert set(response.json()["members"]) == {
        "creator",
        "member-two",
        "member-three",
    }
