"""列表搜索：空串下拉筛选不再触发 422（前端默认 `<option value="">`）。

历史背景：Pydantic v2 不把空串隐式转 None，于是 `status_filter: SomeEnum | None`
之类的参数直接 422；现在通过 BlankToNone 前置校验器吃掉空串。
"""

import uuid
from collections.abc import AsyncIterator

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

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


async def _make_admin_with_perms(
    db_session: AsyncSession,
    perm_codes: list[str],
) -> User:
    """建一个带指定 perm_codes 授权的管理员。

    菜单若已存在（例如被 seed 预置）则直接引用，不插入，避免 code 唯一冲突。
    """
    suffix = uuid.uuid4().hex[:8]
    admin = User(username=f"empty_filter_admin_{suffix}", password_hash=hash_password("x"))
    role = Role(code=f"empty-filter-admin-{suffix}", name="筛选测试管理员")
    db_session.add_all([admin, role])
    await db_session.flush()

    menu_ids: list[int] = []
    for code in perm_codes:
        existing = (
            await db_session.execute(select(Menu).where(Menu.code == code))
        ).scalar_one_or_none()
        if existing is not None:
            assert existing.id is not None
            menu_ids.append(existing.id)
            continue
        menu = Menu(code=code, name=code, type=MenuType.MENU)
        db_session.add(menu)
        await db_session.flush()
        assert menu.id is not None
        menu_ids.append(menu.id)

    db_session.add(UserRole(user_id=admin.id, role_id=role.id))  # type: ignore[arg-type]
    for menu_id in menu_ids:
        db_session.add(RoleMenu(role_id=role.id, menu_id=menu_id))  # type: ignore[arg-type]
    await db_session.commit()
    await rebuild_policies_from_db(db_session)
    return admin


async def _login(client: AsyncClient, user_id: int) -> None:
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user_id)


@pytest.mark.parametrize(
    "path,perms,query",
    [
        (
            "/admin/users",
            ["system:user"],
            "keyword=&status_filter=&dept_id_filter=",
        ),
        ("/admin/roles", ["system:role"], "keyword=&status_filter="),
        ("/admin/positions", ["system:position"], "keyword=&status_filter="),
        ("/admin/levels", ["system:level"], "keyword=&status_filter="),
        ("/admin/dicts", ["system:dict"], "keyword=&status_filter="),
        ("/admin/notices", ["system:notice"], "keyword=&status_filter="),
        (
            "/admin/configs",
            ["system:config"],
            "keyword=&group_name=&status_filter=",
        ),
    ],
)
async def test_list_views_accept_empty_filters(
    client: AsyncClient,
    db_session: AsyncSession,
    path: str,
    perms: list[str],
    query: str,
) -> None:
    """每个列表页带着全空的搜索参数都应返 200，不能 422。"""
    admin = await _make_admin_with_perms(db_session, perms)
    await _login(client, admin.id or 0)

    resp = await client.get(f"{path}?{query}")
    assert resp.status_code == 200, f"{path} 返 {resp.status_code}；body={resp.text[:200]}"
