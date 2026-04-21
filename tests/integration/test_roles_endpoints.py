"""/api/v1/roles/* 集成测试。"""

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
    """每个用例前后重置 enforcer 单例。"""
    await dispose_enforcer()
    enf = await get_enforcer()
    enf.clear_policy()
    await enf.save_policy()
    yield
    await dispose_enforcer()


async def _make_admin_with_perm(
    db_session: AsyncSession,
    *,
    perm_code: str = "system:role",
) -> User:
    """造一个拥有 system:role 权限的普通管理员。"""
    admin = User(username="role_admin", password_hash=hash_password("x"))
    role = Role(code="role-manager", name="角色管理员")
    menu = Menu(code=perm_code, name="角色管理", type=MenuType.MENU)
    db_session.add_all([admin, role, menu])
    await db_session.flush()
    db_session.add_all(
        [
            UserRole(user_id=admin.id, role_id=role.id),  # type: ignore[arg-type]
            RoleMenu(role_id=role.id, menu_id=menu.id),  # type: ignore[arg-type]
        ]
    )
    await db_session.commit()
    await rebuild_policies_from_db(db_session)
    return admin


async def _login_as(client: AsyncClient, user_id: int) -> None:
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user_id)


async def test_list_roles_requires_login(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/roles")
    assert resp.status_code == 401


async def test_list_roles_returns_pagination(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perm(db_session)
    for i in range(3):
        db_session.add(Role(code=f"r{i}", name=f"角色{i}"))
    await db_session.commit()
    await _login_as(client, admin.id or 0)

    resp = await client.get("/api/v1/roles?limit=2")
    assert resp.status_code == 200
    body = resp.json()
    assert body["limit"] == 2
    assert len(body["items"]) == 2
    assert body["total"] >= 4


async def test_create_role_success(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perm(db_session)
    await _login_as(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/roles",
        json={"code": "editor", "name": "编辑"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["code"] == "editor"


async def test_create_role_duplicate_code_409(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perm(db_session)
    await _login_as(client, admin.id or 0)

    await client.post("/api/v1/roles", json={"code": "dup", "name": "A"})
    resp = await client.post("/api/v1/roles", json={"code": "dup", "name": "B"})
    assert resp.status_code == 409


async def test_create_role_bad_code_format_422(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """code 含大写字母 → 422。"""
    admin = await _make_admin_with_perm(db_session)
    await _login_as(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/roles",
        json={"code": "BadCode", "name": "X"},
    )
    assert resp.status_code == 422


async def test_update_role_applies_partial(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perm(db_session)
    target = Role(code="tgt", name="旧名")
    db_session.add(target)
    await db_session.commit()
    await _login_as(client, admin.id or 0)

    resp = await client.patch(
        f"/api/v1/roles/{target.id}",
        json={"name": "新名", "sort_order": 5},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "新名"
    assert body["sort_order"] == 5
    assert body["code"] == "tgt"  # 不改


async def test_delete_role_soft(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    admin = await _make_admin_with_perm(db_session)
    target = Role(code="doomed", name="待删")
    db_session.add(target)
    await db_session.commit()
    target_id = target.id
    assert target_id is not None
    await _login_as(client, admin.id or 0)

    resp = await client.delete(f"/api/v1/roles/{target_id}")
    assert resp.status_code == 204

    resp = await client.get(f"/api/v1/roles/{target_id}")
    assert resp.status_code == 404


async def test_delete_superadmin_blocked(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """系统保留角色 superadmin 不允许删除。"""
    admin = await _make_admin_with_perm(db_session)
    super_role = Role(code="superadmin", name="超级管理员")
    db_session.add(super_role)
    await db_session.commit()
    await _login_as(client, admin.id or 0)

    resp = await client.delete(f"/api/v1/roles/{super_role.id}")
    assert resp.status_code == 409
    assert "系统内置" in resp.json()["detail"]


async def test_delete_role_with_members_blocked(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """角色还有用户绑定时不允许删除。"""
    admin = await _make_admin_with_perm(db_session)
    victim = Role(code="busy", name="忙碌")
    peon = User(username="peon", password_hash="x")
    db_session.add_all([victim, peon])
    await db_session.flush()
    db_session.add(UserRole(user_id=peon.id, role_id=victim.id))  # type: ignore[arg-type]
    await db_session.commit()
    await _login_as(client, admin.id or 0)

    resp = await client.delete(f"/api/v1/roles/{victim.id}")
    assert resp.status_code == 409
    assert "请先解除绑定" in resp.json()["detail"]
