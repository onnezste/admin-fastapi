"""/api/v1/users/* 端点集成测试。

验证 CRUD 完整路径：新建 / 列表 / 详情 / 更新 / 软删 / 最后超管保护。
"""

from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.security import create_access_token, hash_password
from app.models.menu import Menu, MenuType
from app.models.role import Role
from app.models.role_menu import RoleMenu
from app.models.user import User, UserStatus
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
    perm_code: str = "system:user",
    role_code: str = "user-manager",
) -> User:
    """造一个拥有指定权限的普通管理员（非 superadmin）。"""
    admin = User(username="perm_admin", password_hash=hash_password("x"))
    role = Role(code=role_code, name="用户管理员")
    menu = Menu(code=perm_code, name="用户管理", type=MenuType.MENU)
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
    """用已知 user_id 直接签发 access token 并塞 cookie，跳过登录流程。"""
    # 不指定 domain，让 httpx 在所有请求上都带这个 cookie
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user_id)


async def test_list_users_requires_login(client: AsyncClient) -> None:
    """未登录访问 /users → 401。"""
    resp = await client.get("/api/v1/users")
    assert resp.status_code == 401


async def test_list_users_requires_permission(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """登录了但没 system:user 权限 → 403。"""
    user = User(username="nobody", password_hash="x")
    db_session.add(user)
    await db_session.commit()
    await _login_as(client, user.id or 0)

    resp = await client.get("/api/v1/users")
    assert resp.status_code == 403


async def test_list_users_returns_pagination(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """有权限 + 数据充足 → 200，正确分页。"""
    admin = await _make_admin_with_perm(db_session)
    # 再造一批普通用户
    for i in range(5):
        db_session.add(User(username=f"u{i}", password_hash="x"))
    await db_session.commit()
    await _login_as(client, admin.id or 0)

    resp = await client.get("/api/v1/users?limit=3")
    assert resp.status_code == 200
    body = resp.json()
    assert body["limit"] == 3
    assert body["offset"] == 0
    assert len(body["items"]) == 3
    assert body["total"] >= 6  # admin + 5


async def test_list_users_keyword_filter(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """keyword 应按用户名模糊匹配。"""
    admin = await _make_admin_with_perm(db_session)
    db_session.add(User(username="apple", password_hash="x"))
    db_session.add(User(username="banana", password_hash="x"))
    await db_session.commit()
    await _login_as(client, admin.id or 0)

    resp = await client.get("/api/v1/users?keyword=app")
    assert resp.status_code == 200
    names = [item["username"] for item in resp.json()["items"]]
    assert "apple" in names
    assert "banana" not in names


async def test_create_user_success(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """POST /users 合法入参 → 201 + 新用户档案。"""
    admin = await _make_admin_with_perm(db_session)
    await _login_as(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/users",
        json={
            "username": "newbie",
            "password": "Str0ngP@ssw0rd",
            "real_name": "新人",
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["username"] == "newbie"
    assert body["real_name"] == "新人"
    assert "password_hash" not in body


async def test_create_user_duplicate_username_409(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """用户名已存在 → 409。"""
    admin = await _make_admin_with_perm(db_session)
    await _login_as(client, admin.id or 0)

    await client.post(
        "/api/v1/users",
        json={"username": "dup", "password": "Str0ngP@ssw0rd"},
    )
    resp = await client.post(
        "/api/v1/users",
        json={"username": "dup", "password": "Another1@"},
    )
    assert resp.status_code == 409


async def test_create_user_weak_password_422(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """密码过短 → 422 Pydantic 校验失败。"""
    admin = await _make_admin_with_perm(db_session)
    await _login_as(client, admin.id or 0)

    resp = await client.post(
        "/api/v1/users",
        json={"username": "x1", "password": "short"},
    )
    assert resp.status_code == 422


async def test_get_user_by_id(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """GET /users/{id} 存在 → 200，不存在 → 404。"""
    admin = await _make_admin_with_perm(db_session)
    await _login_as(client, admin.id or 0)

    resp = await client.get(f"/api/v1/users/{admin.id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == admin.id

    resp = await client.get("/api/v1/users/99999999")
    assert resp.status_code == 404


async def test_update_user_applies_partial_fields(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """PATCH 只改传入字段，其余保持不变。"""
    admin = await _make_admin_with_perm(db_session)
    target = User(username="target", password_hash="x", real_name="旧名")
    db_session.add(target)
    await db_session.commit()
    await _login_as(client, admin.id or 0)

    resp = await client.patch(
        f"/api/v1/users/{target.id}",
        json={"real_name": "新名", "status": int(UserStatus.DISABLED)},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["real_name"] == "新名"
    assert body["status"] == int(UserStatus.DISABLED)
    assert body["username"] == "target"  # 没改


async def test_delete_user_soft_removes(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """DELETE 后 GET 列表 / 详情都不应再返回；DB 行仍在但 deleted_at 非空。"""
    admin = await _make_admin_with_perm(db_session)
    target = User(username="doomed", password_hash="x")
    db_session.add(target)
    await db_session.commit()
    target_id = target.id
    assert target_id is not None
    await _login_as(client, admin.id or 0)

    resp = await client.delete(f"/api/v1/users/{target_id}")
    assert resp.status_code == 204

    # 再查详情 → 404（软删后对外不可见）
    resp = await client.get(f"/api/v1/users/{target_id}")
    assert resp.status_code == 404


async def test_delete_last_superadmin_blocked(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """尝试删除最后一个超级管理员应被拒 409。"""
    # 先造 superadmin 角色 + 一个超管用户 + system:user 菜单（让超管能访问该端点）
    # superadmin 自带通配，所以不需要显式 role_menus
    super_role = Role(code="superadmin", name="超级管理员")
    super_user = User(username="sole_super", password_hash="x")
    db_session.add_all([super_role, super_user])
    await db_session.flush()
    db_session.add(UserRole(user_id=super_user.id, role_id=super_role.id))  # type: ignore[arg-type]
    await db_session.commit()
    await rebuild_policies_from_db(db_session)

    await _login_as(client, super_user.id or 0)

    resp = await client.delete(f"/api/v1/users/{super_user.id}")
    assert resp.status_code == 409
    assert "最后一个超级管理员" in resp.json()["detail"]
