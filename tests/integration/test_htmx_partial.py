"""HTMX 局部刷新集成测试：带 HX-Request 头返片段，无头返整页。"""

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


async def _make_user_admin(db_session: AsyncSession) -> User:
    admin = User(username="htmx_admin", password_hash=hash_password("x"))
    role = Role(code="htmx-user-admin", name="用户管理员")
    perm = Menu(code="system:user", name="用户管理", type=MenuType.MENU)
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


async def test_list_without_htmx_returns_full_page(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """普通浏览器请求返完整 HTML 页（含 <!DOCTYPE> + 侧边栏）。"""
    admin = await _make_user_admin(db_session)
    await _login(client, admin.id or 0)

    resp = await client.get("/admin/users")
    assert resp.status_code == 200
    assert "<!DOCTYPE html>" in resp.text
    assert "users-table-wrapper" in resp.text
    assert "侧边栏" not in resp.text  # 没有这个字；但应有导航 anchor
    assert "/admin/depts" in resp.text  # 侧栏里的链接


async def test_list_with_htmx_returns_fragment_only(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """HX-Request=true 时只返 table 片段（无 <!DOCTYPE>）。"""
    admin = await _make_user_admin(db_session)
    await _login(client, admin.id or 0)

    resp = await client.get(
        "/admin/users",
        headers={"HX-Request": "true"},
    )
    assert resp.status_code == 200
    assert "<!DOCTYPE html>" not in resp.text
    assert "users-table-wrapper" in resp.text


async def test_delete_with_htmx_returns_updated_fragment(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """HTMX 删除不重定向；返回新 table 片段，里面已经不含被删用户。"""
    admin = await _make_user_admin(db_session)
    victim = User(username="doomed_htmx", password_hash=hash_password("x"))
    db_session.add(victim)
    await db_session.commit()
    await db_session.refresh(victim)

    await _login(client, admin.id or 0)

    resp = await client.post(
        f"/admin/users/{victim.id}/delete",
        headers={"HX-Request": "true"},
    )
    assert resp.status_code == 200
    assert "<!DOCTYPE html>" not in resp.text
    assert "users-table-wrapper" in resp.text
    assert "doomed_htmx" not in resp.text


async def test_delete_without_htmx_still_redirects(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """非 HTMX 提交保持旧行为：302 回列表页。"""
    admin = await _make_user_admin(db_session)
    victim = User(username="doomed_plain", password_hash=hash_password("x"))
    db_session.add(victim)
    await db_session.commit()
    await db_session.refresh(victim)

    await _login(client, admin.id or 0)

    resp = await client.post(f"/admin/users/{victim.id}/delete")
    assert resp.status_code == 302
    assert resp.headers["Location"] == "/admin/users"
