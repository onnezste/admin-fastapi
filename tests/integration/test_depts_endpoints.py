"""/api/v1/depts/* 集成测试：树形操作 + 循环检测 + 子节点保护。"""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.security import create_access_token, hash_password
from app.models.menu import Menu, MenuType
from app.models.role import Role
from app.models.role_menu import RoleMenu
from app.models.user import User
from app.models.user_role import UserRole
from app.rbac import dispose_enforcer, get_enforcer, rebuild_policies_from_db


@pytest.fixture(autouse=True)
async def _reset_enforcer() -> AsyncIterator[None]:
    await dispose_enforcer()
    enf = await get_enforcer()
    enf.clear_policy()
    await enf.save_policy()
    yield
    await dispose_enforcer()


async def _make_dept_admin(db_session: AsyncSession) -> User:
    admin = User(username="dept_admin_tester", password_hash=hash_password("x"))
    role = Role(code="dept-editor-tester", name="部门管理员")
    perm = Menu(code="system:dept", name="部门管理", type=MenuType.MENU)
    db_session.add_all([admin, role, perm])
    await db_session.flush()
    db_session.add_all(
        [
            UserRole(user_id=admin.id, role_id=role.id),  # type: ignore[arg-type]
            RoleMenu(role_id=role.id, menu_id=perm.id),  # type: ignore[arg-type]
        ]
    )
    await db_session.commit()
    await rebuild_policies_from_db(db_session)
    return admin


async def _login(client: AsyncClient, user_id: int) -> None:
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user_id)


async def test_create_dept_success(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_dept_admin(db_session)
    await _login(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/depts",
        json={"code": "hq", "name": "总部"},
    )
    assert resp.status_code == 201


async def test_create_dept_duplicate_409(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_dept_admin(db_session)
    await _login(client, admin.id or 0)

    await client.post("/api/v1/depts", json={"code": "dup", "name": "A"})
    resp = await client.post("/api/v1/depts", json={"code": "dup", "name": "B"})
    assert resp.status_code == 409


async def test_dept_cycle_detection(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """让祖父指向自己的孙子 → 400 循环。"""
    admin = await _make_dept_admin(db_session)
    await _login(client, admin.id or 0)

    g = await client.post("/api/v1/depts", json={"code": "gd", "name": "祖"})
    g_id = g.json()["id"]
    p = await client.post("/api/v1/depts", json={"code": "pd", "name": "父", "parent_id": g_id})
    p_id = p.json()["id"]
    c = await client.post("/api/v1/depts", json={"code": "cd", "name": "子", "parent_id": p_id})
    c_id = c.json()["id"]

    resp = await client.patch(f"/api/v1/depts/{g_id}", json={"parent_id": c_id})
    assert resp.status_code == 400


async def test_delete_dept_with_children_blocked(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_dept_admin(db_session)
    await _login(client, admin.id or 0)

    p = await client.post("/api/v1/depts", json={"code": "par", "name": "父"})
    p_id = p.json()["id"]
    await client.post("/api/v1/depts", json={"code": "chi", "name": "子", "parent_id": p_id})

    resp = await client.delete(f"/api/v1/depts/{p_id}")
    assert resp.status_code == 409
    assert "子部门" in resp.json()["detail"]


async def test_delete_leaf_dept_success(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_dept_admin(db_session)
    await _login(client, admin.id or 0)

    created = await client.post("/api/v1/depts", json={"code": "leaf", "name": "叶"})
    dept_id = created.json()["id"]

    resp = await client.delete(f"/api/v1/depts/{dept_id}")
    assert resp.status_code == 204
    resp = await client.get(f"/api/v1/depts/{dept_id}")
    assert resp.status_code == 404
