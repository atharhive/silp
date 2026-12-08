"""Public registration is disabled by default; enabled demo registration is read-only."""

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from silp_core.errors import Conflict, PermissionDenied
from silp_db.models import User
from support_app import AppRig
from support_skills import EchoSkill


async def test_public_register_is_disabled_by_default(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    async with r.client() as c:
        res = await c.post("/api/v1/register", json={"name": "Demo User"})
        open_ = await c.get("/api/v1/register")
    assert res.status_code == 401
    assert open_.json() == {"enabled": False}


async def test_demo_register_creates_viewer_only_and_rejects_role_choice(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    r.app.public_register = True
    async with r.client() as c:
        assert (await c.get("/api/v1/register")).json() == {"enabled": True}
        created = await c.post("/api/v1/register", json={"name": "Demo User"})
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["role"] == "viewer"
        assert body["api_key"].startswith("silp_")
        no_role_choice = await c.post(
            "/api/v1/register", json={"name": "Demo User", "role": "admin"}
        )
    assert no_role_choice.status_code == 422
    principal = await r.auth.authenticate(body["api_key"])
    assert principal.role == "viewer"


async def test_admin_can_change_user_role_but_viewer_cannot(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    admin = await r.principal("admin")
    viewer = await r.principal("viewer")
    target_id = await r.auth.create_user("Ravi", "viewer")

    with pytest.raises(PermissionDenied):
        await r.admin.set_role(viewer, target_id, "finance")

    out = await r.admin.set_role(admin, target_id, "project_manager")
    assert out == {"user_id": target_id, "role": "project_manager"}
    async with sessions() as session:
        user = await session.get(User, target_id)
        assert user is not None and user.role == "project_manager"


async def test_admin_can_cycle_user_through_every_role(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    admin = await r.principal("admin")
    target_id = await r.auth.create_user("Ravi", "viewer")

    for role in (
        "viewer",
        "site_engineer",
        "finance",
        "project_manager",
        "admin",
        "viewer",
        "service",
    ):
        out = await r.admin.set_role(admin, target_id, role)
        assert out["role"] == role
        async with sessions() as session:
            user = await session.get(User, target_id)
            assert user is not None and user.role == role


async def test_cannot_remove_last_admin(
    sessions: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    r = AppRig(sessions, tmp_path, [EchoSkill("echo")])
    admin = await r.principal("admin")
    with pytest.raises(Conflict, match="last admin"):
        await r.admin.set_role(admin, admin.user_id, "viewer")
