"""Group creation, group listing, and protocol helpers for group delivery."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from server.features.auth import current_user
from server.storage import db

router = APIRouter()

_GROUP_TO_RE = re.compile(r"^group:([1-9][0-9]*)$")


class GroupRequest(BaseModel):
    name: str
    members: list[str]


class Forbidden(HTTPException):
    """HTTP 403 raised when a sender is not a member of a target group."""

    def __init__(self, detail: str = "Sender is not a member of this group") -> None:
        super().__init__(status_code=403, detail=detail)


def is_group(to: str) -> bool:
    """Return whether ``to`` uses the canonical ``group:<id>`` address."""
    return _GROUP_TO_RE.fullmatch(to) is not None


async def recipients(sender: str, to: str) -> list[str]:
    """Resolve a direct or group destination to usernames for delivery.

    This is async because membership lives in SQLite. For groups, all members
    (including the sender) are returned after confirming the sender is a member.
    """
    if not is_group(to):
        return [to]
    await db.init_db()
    match = _GROUP_TO_RE.fullmatch(to)
    assert match is not None
    members = await db.group_members(int(match.group(1)))
    if members is None or sender not in members:
        raise Forbidden("Sender is not a member of this group")
    return members


@router.get("/api/groups")
async def list_groups(username: str = Depends(current_user)) -> list[dict[str, object]]:
    await db.init_db()
    return await db.groups_for_user(username)


@router.post("/api/groups", status_code=201)
async def create_group(
    request: GroupRequest,
    username: str = Depends(current_user),
) -> dict[str, object]:
    await db.init_db()
    name = request.name.strip()
    if not name or len(name) > 80:
        raise HTTPException(status_code=422, detail="Group name must be 1-80 characters")
    members = list(dict.fromkeys(member.strip() for member in request.members if member.strip()))
    if len({username, *members}) < 3:
        raise HTTPException(
            status_code=422,
            detail="A group must have at least 3 members, including its creator.",
        )
    try:
        group_id = await db.create_group(name, username, members)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    group_members = await db.group_members(group_id) or []
    return {"id": group_id, "name": name, "members": group_members}
